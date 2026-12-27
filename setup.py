from pathlib import Path

from setuptools import find_packages, setup


ROOT = Path(__file__).resolve().parent

setup(
    name="GeMote",
    version="0.1.0",
    description="UI-independent E-mote PSB parser and OpenGL 3.3 Core renderer",
    long_description=(ROOT / "README.md").read_text(encoding="utf-8"),
    long_description_content_type="text/markdown",
    author="巧克力Chocola",
    license="MIT",
    license_files=["LICENSE"],
    python_requires=">=3.10",
    packages=find_packages(include=["asset", "asset.*", "shader", "shader.*"]),
    py_modules=["main"],
    include_package_data=True,
    zip_safe=False,
    keywords=["emote", "psb", "opengl", "2d", "animation"],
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
        "qt": ["PyQt5>=5.15,<6"],
        "tk": ["pyopengltk>=0.0.4"],
        "test": ["PyQt5>=5.15,<6", "pyopengltk>=0.0.4"],
    },
)
