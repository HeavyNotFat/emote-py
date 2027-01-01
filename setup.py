from pathlib import Path

from setuptools import find_packages, setup

ROOT = Path(__file__).resolve().parent

setup(
    name="emote-py",
    version="1.6.0",
    description="A Python library for rendering E-mote models with OpenGL, featuring built-in PSB parsing and texture preprocessing.",
    long_description=(ROOT / "README.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown",
    author="巧克力Chocola",
    license="MIT",
    license_files=["LICENSE"],
    python_requires=">=3.10",
    packages=find_packages(include=["emote", "emote.*", "viewer", "viewer.*"]),
    include_package_data=True,
    zip_safe=False,
    keywords=["e-mote", "psb", "opengl", "2d", "animation"],
    classifiers=[
        "Programming Language :: Python :: 3",
        "Operating System :: OS Independent",
        "Topic :: Multimedia :: Graphics",
        "Topic :: Software Development :: Libraries :: Python Modules",
    ],
    install_requires=[
        "numpy>=1.24",
        "PyOpenGL>=3.1.9",
        "lz4>=4.3,<5",
    ],
    extras_require={
        "PyQt5": ["PyQt5>=5.15,<6"],
        "test": ["PyQt5>=5.15,<6"],
        "viewer": ["PyQt5>=5.15,<6"],
    },
    entry_points={"gui_scripts": ["emote-viewer=viewer.app:main"]},
)
