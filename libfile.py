"""Made files on their way into the library: all at once (a .part file, then renamed), and only when they're new. A file that's
the same as the one there, byte for byte, stays as it is, with its date: players that keep their own copy of the library
(a karaoke box, a tablet) go by size and date (the contract's ETag), and one changed word would have them fetch the whole
video again."""
import filecmp, os, shutil


def same(a, b):
    """Two files with the same bytes (read, not guessed from their dates)."""
    try:
        if os.path.getsize(a) != os.path.getsize(b):
            return False
        filecmp.clear_cache()   # (it remembers by size and date)
        return filecmp.cmp(a, b, shallow=False)
    except OSError:
        return False


def put(src, dst):
    """Copy src to dst, unless it's there already. True if it was written."""
    if same(src, dst):
        return False
    d, name = os.path.split(dst)
    tmp = os.path.join(d, f".{name}.part")
    try:
        shutil.copyfile(src, tmp)
        os.replace(tmp, dst)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    return True
