"""Confinement Linux après chargement des bibliothèques, avant lecture du PDF."""
import ctypes as c
import errno
import sys


def restrict_worker():
    if sys.platform != 'linux':
        return  # Développement macOS uniquement.
    lib = c.CDLL('libseccomp.so.2')
    lib.seccomp_init.argtypes = [c.c_uint32]
    lib.seccomp_init.restype = c.c_void_p
    lib.seccomp_syscall_resolve_name.argtypes = [c.c_char_p]
    lib.seccomp_rule_add.argtypes = [c.c_void_p, c.c_uint32, c.c_int, c.c_uint]
    lib.seccomp_attr_set.argtypes = [c.c_void_p, c.c_int, c.c_uint32]
    lib.seccomp_load.argtypes = [c.c_void_p]
    lib.seccomp_release.argtypes = [c.c_void_p]
    lib.seccomp_release.restype = None

    # SCMP_ACT_ERRNO(EPERM) par défaut. Seuls les descripteurs hérités
    # restent utilisables. Aucun accès réseau, open, exec ou clone.
    ctx = lib.seccomp_init(0x00050000 | errno.EPERM)
    if not ctx:
        raise RuntimeError('Initialisation seccomp impossible')
    try:
        if lib.seccomp_attr_set(ctx, 4, 1):  # SCMP_FLTATR_CTL_TSYNC
            raise RuntimeError("Synchronisation seccomp impossible")
        for name in b"""
            read write readv writev close lseek fstat
            mmap munmap mremap mprotect madvise brk
            rt_sigaction rt_sigprocmask rt_sigreturn sigaltstack
            futex sched_yield clock_gettime gettimeofday getrandom
            getpid gettid getuid geteuid exit exit_group
        """.split():
            nr = lib.seccomp_syscall_resolve_name(name)
            if nr < 0 or lib.seccomp_rule_add(ctx, 0x7fff0000, nr, 0):
                raise RuntimeError(f'Erreur de règle seccomp {name!r}')
        if lib.seccomp_load(ctx):
            raise RuntimeError('Activation seccomp impossible')
    finally:
        lib.seccomp_release(ctx)
