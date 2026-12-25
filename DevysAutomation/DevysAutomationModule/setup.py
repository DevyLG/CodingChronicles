from setuptools import setup, find_packages

setup(
    name="devys_auto",
    version="2.0.0",
    description="Easy game automation: click, type, and find things on screen.",
    packages=find_packages(),
    install_requires=[
        "opencv-python",
        "mss",
        "numpy",
    ],
    python_requires=">=3.9",
)
