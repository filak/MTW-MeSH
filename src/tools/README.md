# MTW Tools folder

Run the tools from the project root. For example:

```powershell
python src/tools/mesh-nt2trx.py --help
```

The Windows build script reads the tool sources from `src/tools/`.
It places the tool executables in `dist/tools/`.

When you run `mesh-get-inactive.py` from source, it writes `mesh_inactive.ttl`
in `src/tools/`.
