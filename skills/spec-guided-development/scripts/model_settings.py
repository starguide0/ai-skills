"""Explicit role defaults; never inherit the coordinator's model implicitly."""
def options(args, role):
    model = getattr(args, role + '_model', None) or ('gpt-6-luna' if role == 'repair' else 'gpt-6.1-sol')
    effort = getattr(args, role + '_effort', None) or ('high' if role == 'repair' else 'medium')
    if not isinstance(model, str) or not model.strip() or effort not in ('low', 'medium', 'high', 'xhigh'):
        raise ValueError('Invalid explicit model or reasoning effort')
    return ['--model', model, '-c', 'model_reasoning_effort="' + effort + '"']


def add_arguments(parser):
    for role, model, effort in [('review', 'gpt-6.1-sol', 'medium'), ('repair', 'gpt-6-luna', 'high')]:
        parser.add_argument('--' + role + '-model', default=model)
        parser.add_argument('--' + role + '-effort', default=effort, choices=['low', 'medium', 'high', 'xhigh'])
