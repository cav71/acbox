import sys

MAP = {
    # name: (path, function)
    "info": ("info", "main"),
    "tomlcat": ("acbox.toolbox.tomlcat", "main"),
    "packer": ("acbox.toolbox.packer", "main"),
}


def main():
    if len(sys.argv) == 1 or sys.argv[1] not in MAP:
        print(f"acbox [{'|'.join(MAP)}]", file=sys.stderr)
        sys.exit(0)
    name, sys.argv = sys.argv[1], sys.argv[2:]
    modname, modfn = MAP[name]

    # if modname.count("."):
    #     modpath = Path(__file__).parent.parent.parent
    #     modpath /= modpath.with_segments(*modname.split(".")).with_suffix(".py")
    # else:
    #     modpath = Path(__file__).parent / f"{modname}.py"
    # sys.argv.insert(0, str(modpath))

    mod = __import__(modname if modname.count(".") else f"acbox.scripts.{modname}", fromlist=[modfn])
    sys.argv.insert(0, str(mod.__file__))
    getattr(mod, modfn)()


if __name__ == "__main__":
    main()
