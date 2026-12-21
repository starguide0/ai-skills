"""Normative content ownership checks; semantic classification remains a review task."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import posixpath
import re
from urllib.parse import unquote, urlsplit


def pointer(value, location):
    if location == '':
        return value
    if not isinstance(location, str) or not location.startswith('/'):
        raise ValueError('Expected JSON pointer')
    for token in location[1:].split('/'):
        if re.search(r'~(?![01])', token):
            raise ValueError('Invalid JSON pointer escape')
        token = token.replace('~1','/').replace('~0','~')
        if isinstance(value, list):
            if not re.fullmatch(r'0|[1-9][0-9]*', token):
                raise ValueError('Invalid array index')
            value = value[int(token)]
        elif isinstance(value, dict):
            value = value[token]
        else:
            raise ValueError('Pointer does not address an object or array')
    return value


def audit(root, cfg, overrides=None, candidate_values=None):
    from spec_ir import read_data
    import workflow_policy
    policy = workflow_policy.load('content-policy')
    root = Path(root).resolve()
    overrides = overrides or {}
    candidate_values = candidate_values or {}
    documents = {d['path']: d for d in cfg['documents'] if Path(d['path']).suffix == '.json'}
    if (set(overrides) | set(candidate_values)) - set(documents) or set(overrides) & set(candidate_values):
        raise ValueError('Candidate override must name a registered JSON owner')
    errors, nodes, groups, categories = [], {}, defaultdict(list), {}

    def issue(code, path, location, **details):
        errors.append(dict(code=code, path=path, pointer=location, **details))

    def safe(name):
        if not isinstance(name,str) or not name or '\\' in name or ':' in name or name.startswith('/'):
            raise ValueError('Expected project-relative POSIX path')
        resolved = (root/name).resolve()
        if not resolved.is_relative_to(root):
            raise ValueError('Content path outside project')
        return resolved

    for name, doc in documents.items():
        allowed = doc.get('content_categories', policy['document_kinds'].get(doc['kind']))
        if allowed is not None and (not isinstance(allowed,list) or not allowed or
                any(not isinstance(c,str) for c in allowed) or len(set(allowed)) != len(allowed) or any(c not in policy['categories'] for c in allowed) or
                ('workflow' in allowed and allowed != ['workflow'])):
            raise ValueError('Invalid content_categories: '+name)
        expected = policy['document_kinds'].get(doc['kind'])
        if expected is not None and allowed is not None and not set(allowed) <= set(expected):
            raise ValueError('content_categories conflict with registered document kind: '+name)
        categories[name] = allowed
        value = candidate_values[name] if name in candidate_values else read_data(safe(overrides.get(name,name)))
        sections = []
        if isinstance(value,dict):
            sections += ['/'+key for key in ('rules','invariants') if key in value]
            if isinstance(value.get('operations'),list):
                sections += ['/operations/'+str(i)+'/constraints' for i,op in enumerate(value['operations'])
                             if isinstance(op,dict) and 'constraints' in op]
        custom = doc.get('content_sections',[])
        if not isinstance(custom,list) or not all(isinstance(s,str) for s in custom):
            raise ValueError('content_sections must be a JSON-pointer array: '+name)
        sections += custom
        for section in dict.fromkeys(sections):
            try:
                items = pointer(value,section)
            except (KeyError,IndexError,TypeError,ValueError):
                issue('missing-content-section',name,section)
                continue
            if not isinstance(items,(list,dict)):
                issue('invalid-content-section',name,section)
                continue
            exact = {}
            entries = items.items() if isinstance(items,dict) else enumerate(items)
            for i,item in entries:
                location = section+'/'+str(i).replace('~','~0').replace('/','~1')
                if (name,location) in nodes:
                    continue
                nodes[name,location] = item
                encoded = json.dumps(item,sort_keys=True,ensure_ascii=True,separators=(',',':'),allow_nan=False)
                is_reference = isinstance(item,dict) and '$ref' in item
                if not is_reference and encoded in exact:
                    issue('duplicate-definition',name,location,definition=exact[encoded])
                else:
                    exact[encoded] = location
                category = item.get('category') if isinstance(item,dict) else None
                if isinstance(item,dict) and 'category' in item:
                    if not isinstance(category,str) or category not in policy['categories'] or allowed is None or category not in allowed:
                        issue('misclassified-content',name,location,category=category,owner_kind=doc['kind'])
                text = item if isinstance(item,str) else item.get('text') if isinstance(item,dict) else None
                if isinstance(text,str):
                    groups[text].append({'path':name,'pointer':location,'scope':section})

    refs = {}
    by_id = {d['id']:d for d in cfg['documents']}
    def dependencies(doc):
        seen, queue = set(), list(doc.get('depends_on',[]))
        while queue:
            ident = queue.pop()
            if ident in seen:
                continue
            seen.add(ident)
            if ident in by_id:
                queue.extend(by_id[ident].get('depends_on',[]))
        return seen

    for (name,location), item in nodes.items():
        if not isinstance(item,dict) or '$ref' not in item:
            continue
        try:
            if set(item) != {'$ref'} or not isinstance(item['$ref'],str):
                raise ValueError('Reference must contain only $ref')
            uri = urlsplit(item['$ref'])
            if uri.scheme or uri.netloc or uri.query or not uri.fragment.startswith('/'):
                raise ValueError('Expected local normative JSON reference')
            relative = unquote(uri.path)
            if '\\' in relative or ':' in relative or relative.startswith('/'):
                raise ValueError('Reference must remain inside project')
            target = posixpath.normpath(posixpath.join(posixpath.dirname(name),relative)) if relative else name
            safe(target)
            target_pointer = unquote(uri.fragment)
            # Validate escape/index syntax independently of target membership.
            if re.search(r'~(?![01])',target_pointer):
                raise ValueError('Invalid pointer escape')
        except (ValueError,TypeError):
            issue('invalid-reference',name,location)
            continue
        if target not in documents:
            issue('unknown-reference',name,location,target=target)
        elif (target,target_pointer) not in nodes:
            issue('non-normative-target',name,location,target=target+'#'+target_pointer)
        elif target != name and documents[target]['id'] not in dependencies(documents[name]):
            issue('undeclared-dependency',name,location,target=target)
        elif categories[target] == ['workflow'] and categories[name] != ['workflow']:
            issue('misclassified-reference',name,location,target=target)
        else:
            refs[name,location] = (target,target_pointer)
    visited = set()
    for origin in refs:
        chain, seen = [], set()
        current = origin
        while current in refs and current not in visited:
            if current in seen:
                issue('reference-cycle',current[0],current[1])
                break
            chain.append(current)
            seen.add(current)
            current = refs[current]
        visited.update(chain)
    candidates = []
    for text, locations in groups.items():
        fingerprints = {json.dumps(nodes[r['path'],r['pointer']],sort_keys=True,ensure_ascii=True) for r in locations}
        if len({(r['path'],r['scope']) for r in locations}) > 1 or (len(locations)>1 and len(fingerprints)>1):
            candidates.append({'code':'possible-shared-definition','text_sha256':hashlib.sha256(text.encode()).hexdigest(),
                               'locations':locations})
    return {'version':1,'checked_paths':sorted(documents),'normative_units':len(nodes),
            'explicitly_classified_units':sum(isinstance(v,dict) and 'category' in v for v in nodes.values()),
            'errors':errors,'review_candidates':candidates,'mechanically_valid':not errors,
            'semantic_review_required':True,
            'limit':'Exact equality and declared categories/references only. Review paraphrases, business meaning, scope and unlabelled workflow text. No automatic deletion.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root',type=Path,required=True)
    parser.add_argument('--candidate',action='append',default=[],metavar='CANONICAL=DRAFT')
    args = parser.parse_args()
    try:
        import sdd
        pairs = [value.split('=',1) for value in args.candidate]
        if any(len(pair)!=2 for pair in pairs) or len({p[0] for p in pairs})!=len(pairs):
            raise ValueError('Candidates require distinct CANONICAL=DRAFT pairs')
        root = args.root.resolve()
        result = audit(root,sdd.config(root),dict(pairs))
    except (OSError,ValueError,KeyError,TypeError) as exc:
        print(json.dumps({'mechanically_valid':False,'error':str(exc)}))
        return 1
    print(json.dumps(result,ensure_ascii=True,indent=2))
    return 0 if result['mechanically_valid'] else 1

if __name__=='__main__':
    raise SystemExit(main())
