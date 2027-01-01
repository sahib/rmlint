import errno
import fcntl
import os
import pty
import re
import select
import struct
import subprocess
import termios
import time

from tests.utils import RMLINT_BINARY, create_file, get_testdir, run_rmlint


def test_just_call_it():
    create_file('1234', 'a')
    create_file('1234', 'b')

    # This test is more or less here to make sure some util functions
    # are called from our tests. We don't test any results; basically
    # only if they fatally crash or create valgrind errors.
    # Also, you shouldn't see any output on the test run.
    run_rmlint(
        '-S a',
        outputs=['fdupes', 'stamp', 'progressbar', 'summary', 'pretty', 'py'],
        uses_py_formatter=True,
    )

    def call(*args):
        return subprocess.check_output(
            [RMLINT_BINARY, *args, get_testdir()], cwd=get_testdir()
        )

    # Check if the -g option does weird things. (i.e. segfault)
    call('-g', '-c', 'progressbar:ascii')
    call('-g', '-c', 'progressbar:fancy')
    call('-g', '-O', 'fdupes')
    call('-g')

    for silly_option in ['-ppp', '-PPPP']:
        try:
            call('-VV', silly_option)
        except subprocess.CalledProcessError:
            pass
        else:
            assert False


def test_progressbar_preprocessing_count():
    create_file('foo', 'a/foo')

    master, slave = pty.openpty()
    fcntl.ioctl(slave, termios.TIOCSWINSZ, struct.pack('HHHH', 24, 120, 0, 0))
    try:
        proc = subprocess.Popen(
            [RMLINT_BINARY, '-o', 'progressbar', '-o', 'summary',
             '-T', 'df', '-s', '1G', 'a'],
            cwd=get_testdir(), stdin=slave, stdout=slave, stderr=slave,
        )
    finally:
        os.close(slave)

    output = bytearray()
    deadline = time.monotonic() + 10
    try:
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or not select.select([master], [], [], remaining)[0]:
                proc.kill()
                raise TimeoutError('rmlint did not finish')
            try:
                chunk = os.read(master, 4096)
            except OSError as ex:
                if ex.errno == errno.EIO:
                    break
                raise
            if not chunk:
                break
            output.extend(chunk)
    finally:
        os.close(master)

    assert proc.wait(timeout=10) == 0
    text = re.sub(rb'\x1b\[[0-9;]*m', b'', bytes(output)).decode()
    counts = re.findall(r'reduces files to (\d+)', text)
    assert counts and set(counts) == {'0'}


def test_fdups_and_traversed_dirs_in_summary():
    # Traversed directories should not be listed as lint by fdupes nor
    # counted in the summary.

    create_file('xxx', 'dir_a/1')
    create_file('xxx', 'dir_b/1')
    create_file('', 'empty')

    _, *data, _, fdupes, summary = run_rmlint(
        '-S a', outputs=['fdupes', 'summary']
    )

    assert len(data) == 3

    # this tree has no empty dirs, so nothing listed should be a directory
    listed = [line.strip() for line in fdupes.splitlines() if line.strip()]
    assert [path for path in listed if os.path.isdir(path)] == []

    # the empty file is the only valid count, not the directories
    assert '1 other suspicious item(s)' in summary
