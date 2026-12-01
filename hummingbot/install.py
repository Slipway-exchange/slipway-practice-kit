"""Install the Slipway connector into a Hummingbot installation.

    python install.py                 # the hummingbot package this Python imports (pip install hummingbot)
    python install.py ~/hummingbot    # a source checkout (git clone of hummingbot/hummingbot)

It copies slipway/ into hummingbot/connector/exchange/slipway/, plus the practice kit's signer
(../python/slipway_practice.py), so the connector signs with the same code as the rest of the kit.
"""
import os
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))


def target_dir(arg=None):
    if arg:
        root = os.path.expanduser(arg)
        pkg = os.path.join(root, "hummingbot") if os.path.isdir(os.path.join(root, "hummingbot", "connector")) else root
    else:
        import hummingbot
        pkg = os.path.dirname(os.path.abspath(hummingbot.__file__))
    exch = os.path.join(pkg, "connector", "exchange")
    if not os.path.isdir(exch):
        sys.exit("no hummingbot/connector/exchange under %s" % pkg)
    return os.path.join(exch, "slipway")


def main():
    dst = target_dir(sys.argv[1] if len(sys.argv) > 1 else None)
    if os.path.isdir(dst):
        shutil.rmtree(dst)
    shutil.copytree(os.path.join(HERE, "slipway"), dst, ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(os.path.join(HERE, "..", "python", "slipway_practice.py"), os.path.join(dst, "slipway_practice.py"))
    print("Slipway connector installed in " + dst)


if __name__ == "__main__":
    main()
