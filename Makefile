# Zennoxa Shield public repository. The CLI ships as a release binary; these
# targets only wrap what anyone can run without the engine source.
.PHONY: help benchmark-owasp benchmark-owasp-testcode

help:
	@echo "make benchmark-owasp TAG=v0.8.0            reproduce the published OWASP Benchmark headline"
	@echo "                                           (scans the whole BenchmarkJava checkout: +1.000)"
	@echo "make benchmark-owasp-testcode TAG=v0.8.0   the same, scanning only the testcode folder (+0.912)"
	@echo "Both download the tagged binary, verify it against SHA256SUMS, fetch the pinned"
	@echo "dataset, check its checksum, scan, score and print REPRODUCED or NOT REPRODUCED."

TAG ?=
benchmark-owasp:
	bench/owasp/reproduce.sh $(TAG)

benchmark-owasp-testcode:
	bench/owasp/reproduce.sh --testcode-only $(TAG)
