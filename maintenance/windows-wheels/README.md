# Zeep 5.0.0 wheel checks on Windows

The [upstream test workflow](https://github.com/mvantellingen/python-zeep/blob/194c862d1bfc3abaf3d16ea1dfb121d271c06b58/.github/workflows/python-test.yml) installs the async extra using a frozen lock. These checks exercise the published wheel with and without the async extra, resolving dependencies from PyPI. They also test reading a cache created by the previous release.

## Results on December 19, 2026

All five CPython versions from 3.11 through 3.15 produced the same results on Windows 10 x64. The [run log](results.txt) includes the patch versions and library versions.

| Check | Outcome |
| --- | --- |
| Read a WSDL cached by 4.3.3 at a fractional second | Passed on all five |
| Sync and async SOAP 1.1 request and integer reply | Passed on all five with mocked HTTP |
| Read a WSDL cached by 4.3.3 at a whole UTC second | Reproduced [#1507](https://github.com/mvantellingen/python-zeep/issues/1507) on all five. SQLite raised a timestamp conversion error. |
| Create an async transport without the async extra | All five raised the intended installation hint and an additional cleanup exception tracked in [#1515](https://github.com/mvantellingen/python-zeep/pull/1515). |

The two errors also occurred before 5.0.0. The run did not test the proposed fixes, live SOAP endpoints, TLS or XML signatures.

## Reproduce

Run the following from this directory with Python 3.11 or later and [uv](https://docs.astral.sh/uv/) on your path.

```sh
python matrix.py --exclude-newer 2026-12-19T10:00:00Z
```

Pass a minor version such as `3.13` to run only that interpreter. Omit the cutoff to test current dependencies. The cutoff limits package upload dates. It does not pin Python patch versions or guarantee that packages stay available. The script pins both Zeep wheels by URL and SHA-256 using PyPI metadata for [4.3.3](https://pypi.org/pypi/zeep/4.3.3/json) and [5.0.0](https://pypi.org/pypi/zeep/5.0.0/json).

Setup needs network access to download missing wheels and may install missing interpreters through uv. Each Python version gets a temporary directory shared by three isolated probes.

1. Zeep 4.3.3 writes two WSDL cache entries. A controlled clock produces one timestamp with microseconds and one without. The probe verifies both stored timestamps.
2. The base install of 5.0.0 loads that WSDL, serializes a SOAP request and parses the mocked response. It also checks the whole-second cache entry and captures any exception from cleanup after a missing-extra error.
3. The async install of 5.0.0 calls the same operation through a mocked HTTPX transport.

Each probe blocks outbound connections and DNS lookups during Zeep calls. The two known errors are reported as `XFAIL` so the remaining checks can run. Use `--strict` to return a nonzero status for those errors. Unexpected failures stop the run immediately.

These independent checks were created and run with Codex assistance.
