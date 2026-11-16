# Representative physics fixture

The optional local fixture `hensen-2015.pdf` is the unchanged arXiv v1 PDF of:

B. Hensen et al., **Experimental loophole-free violation of a Bell inequality using entangled electron spins separated by 1.3 km**, arXiv:1508.05949v1 (2015), later published in Nature 526, 682–686.

- [Original arXiv record](https://arxiv.org/abs/1508.05949v1)
- [Original PDF](https://arxiv.org/pdf/1508.05949v1)
- SHA-256: `c4acd5fca880cdc64fd3273f6d80e0c7d3055954b4522f1aa89111891f212d06`
- Eight pages; imported locally, never sent to a model by the example action.

PDF files are excluded from Git. To enable the example-paper action, download the fixture locally from the repository root:

```sh
curl --fail --location https://arxiv.org/pdf/1508.05949v1 --output examples/hensen-2015.pdf
shasum -a 256 examples/hensen-2015.pdf
```

Verify the checksum above before using it. Download it before building an installed release if you want the example available there. The PDF remains subject to its authors' rights and the license on its source record; it is not relicensed as application code.

This is an engineering fixture, not an annotated scientific evaluation corpus. Offline extraction is intentionally labeled as unreviewed sentence suggestions. No claim in the paper is declared verified by including it.
