"""Bounded subprocess calls with owned-descendant cleanup on timeout."""
import os
import signal
import shutil
import subprocess
import ctypes


def _windows_job(process):
    """Attach the suspended child before it can create descendants."""
    from ctypes import wintypes
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    if not kernel.AssignProcessToJobObject(job, int(process._handle)):
        error = ctypes.WinError(ctypes.get_last_error())
        kernel.CloseHandle(job)
        raise error
    resume = ctypes.WinDLL('ntdll').NtResumeProcess
    resume.argtypes = [wintypes.HANDLE]
    resume.restype = ctypes.c_long
    if resume(int(process._handle)) < 0:
        kernel.CloseHandle(job)
        raise OSError('Cannot resume owned subprocess')
    return job


def _close_job(job):
    if job is not None:
        from ctypes import wintypes
        close = ctypes.WinDLL('kernel32', use_last_error=True).CloseHandle
        close.argtypes = [wintypes.HANDLE]
        close(job)


class ProcessTreeTerminationError(subprocess.TimeoutExpired):
    teardown_failed = True

    def __str__(self):
        return super().__str__() + '; process tree cleanup could not be confirmed'


def teardown_failed(value):
    if isinstance(value, dict):
        return value.get('teardown_failed') is True or any(teardown_failed(v) for v in value.values())
    if isinstance(value, list):
        return any(teardown_failed(v) for v in value)
    return False


def _posix_descendants(pid):
    # The nested runner stays in its owner's group so outer timeouts can kill
    # the whole group. A nested timeout must kill only its own descendants.
    proc = subprocess.run(['ps', '-eo', 'pid=,ppid='], capture_output=True, text=True, timeout=3)
    if proc.returncode:
        raise OSError('Cannot enumerate owned descendants')
    parents = {}
    for line in proc.stdout.splitlines():
        child, parent = map(int, line.split())
        parents[child] = parent
    owned = {pid}
    while True:
        added = {child for child, parent in parents.items() if parent in owned}
        if added <= owned:
            return owned
        owned |= added


def _terminate_tree(process, owns_group):
    if os.name == 'nt':
        from ctypes import wintypes
        terminate = ctypes.WinDLL('kernel32', use_last_error=True).TerminateJobObject
        terminate.argtypes = [wintypes.HANDLE, wintypes.UINT]
        terminate.restype = wintypes.BOOL
        if not terminate(process._sdd_job, 1):
            raise ctypes.WinError(ctypes.get_last_error())
        process.communicate(timeout=5)
        return
    elif owns_group:
        os.killpg(process.pid, signal.SIGKILL)
    else:
        # Freeze descendants before killing them to avoid child-spawn races.
        owned = {process.pid}
        for _ in range(4):
            for pid in owned:
                try:
                    os.kill(pid, signal.SIGSTOP)
                except ProcessLookupError:
                    pass
            current = _posix_descendants(process.pid)
            if current <= owned:
                break
            owned |= current
        else:
            raise OSError('Child tree did not stabilize')
        for pid in sorted(owned - {process.pid}, reverse=True) + [process.pid]:
            try:
                os.kill(pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
    process.communicate(timeout=5)


def run(args, *, input=None, capture_output=False, timeout=None, check=False, **kwargs):
    """subprocess.run-compatible subset used by the SDD tools.

    Timeout cleanup is bounded. If cleanup cannot be confirmed, callers must
    retain their execution guard and require inspection before another run.
    """
    if kwargs.get('shell'):
        raise ValueError('Shell command strings are not supported')
    if input is not None:
        if kwargs.get('stdin') is not None:
            raise ValueError('stdin and input cannot both be supplied')
        kwargs['stdin'] = subprocess.PIPE
    if capture_output:
        if kwargs.get('stdout') is not None or kwargs.get('stderr') is not None:
            raise ValueError('capture_output cannot be combined with stdout/stderr')
        kwargs['stdout'] = kwargs['stderr'] = subprocess.PIPE
    env = dict(kwargs.pop('env', os.environ))
    nested = env.get('_SDD_PROCESS_TREE') == '1'
    owns_group = os.name != 'nt' and not nested
    env['_SDD_PROCESS_TREE'] = '1'
    if os.name != 'nt':
        kwargs['start_new_session'] = owns_group
    if os.name == 'nt':
        if (isinstance(args, (list, tuple)) and args and isinstance(args[0], str)
                and not any(c in args[0] for c in '/\\:') and not os.path.splitext(args[0])[1]):
            resolved = shutil.which(args[0], path=env.get('PATH'))
            if resolved:
                # Windows may interpret batch arguments through cmd even with shell=False.
                if resolved.lower().endswith(('.cmd', '.bat')):
                    for arg in (resolved, *args[1:]):
                        if any(c in os.fsdecode(arg) for c in '"&|<>^%!\r\n'):
                            raise ValueError('Unsafe Windows batch argument')
                args = [resolved, *args[1:]]
        kwargs['creationflags'] = kwargs.get('creationflags', 0) | 0x00000004  # CREATE_SUSPENDED
    process = subprocess.Popen(args, env=env, **kwargs)
    job = None
    if os.name == 'nt':
        try:
            job = process._sdd_job = _windows_job(process)
        except OSError:
            process.kill()
            process.wait(timeout=5)
            raise
    try:
        stdout, stderr = process.communicate(input, timeout=timeout)
    except subprocess.TimeoutExpired as exc:
        try:
            _terminate_tree(process, owns_group)
        except (OSError, ValueError, subprocess.TimeoutExpired) as cleanup:
            # Do not wait indefinitely, and do not claim that the descendants
            # are gone merely because the direct child has exited.
            raise ProcessTreeTerminationError(args, timeout, output=exc.output, stderr=exc.stderr) from cleanup
        raise subprocess.TimeoutExpired(args, timeout, output=exc.output, stderr=exc.stderr) from None
    finally:
        _close_job(job)
    result = subprocess.CompletedProcess(args, process.returncode, stdout, stderr)
    if check:
        result.check_returncode()
    return result
