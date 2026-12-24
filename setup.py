"""
Setup file for the basicfit package
"""

from setuptools import setup

setup(
    name="basicfit",
    version="1.3.0",
    description="An unofficial async Python client for the Basic-Fit app API",
    author="AboveColin",
    author_email="colin@cdevries.dev",
    packages=["basicfit"],
    install_requires=[
        "aiohttp",
        "curl_cffi>=0.14",
    ],
    extras_require={
        "test": ["pytest>=8", "pytest-asyncio>=1.0", "pytest-cov"],
    },
    python_requires=">=3.11",
    url="https://github.com/abovecolin/basicfit",
    license="MIT",
    classifiers=[
        "License :: OSI Approved :: MIT License",
        "Programming Language :: Python :: 3",
        "Operating System :: OS Independent",
    ],
    long_description_content_type="text/markdown",
    long_description=open("README.md", encoding="utf-8").read(),
)
