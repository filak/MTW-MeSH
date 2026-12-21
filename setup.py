"""Include approved public instance defaults in wheels without duplicating sources."""

from pathlib import Path
import shutil

from setuptools import setup
from setuptools.command.build_py import build_py


class BuildWithDefaults(build_py):
    """Copy only public defaults, never instance credentials or runtime data."""

    def run(self) -> None:
        super().run()
        source = Path(__file__).parent / "instance"
        destination = Path(self.build_lib) / "mtw/defaults"
        for pattern in (
            "conf/mesh_tree_top_cs.json",
            "conf/mesh_tree_top_fr.json",
            "conf/mtw.ini",
            "conf/mesh.ttl",
            "conf/norm_chars_table.tsv.txt",
            "conf/cred/mtw.secrets.example.ini",
            "resources/**/*",
        ):
            for path in source.glob(pattern):
                if path.is_file() and path.name != "pid_counter.json":
                    target = destination / path.relative_to(source)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copyfile(path, target)


setup(cmdclass={"build_py": BuildWithDefaults})
