#!/bin/sh
# Regenerate gRPC stubs from the pinned protos in proto/ (source: github.com/zcash/lightwallet-protocol).
set -eu
cd "$(dirname "$0")/.."
python -m grpc_tools.protoc -Iproto --python_out=src/lwd_conformance --grpc_python_out=src/lwd_conformance \
  proto/service.proto proto/compact_formats.proto
rm -f src/lwd_conformance/compact_formats_pb2_grpc.py
# make the generated imports package-relative
python - <<'PY'
import pathlib, re
for f, old in [("service_pb2.py", "import compact_formats_pb2"), ("service_pb2_grpc.py", "import compact_formats_pb2"),
               ("service_pb2_grpc.py", "import service_pb2")]:
    p = pathlib.Path("src/lwd_conformance") / f
    s = p.read_text()
    s = re.sub(r"^" + re.escape(old) + r"\b", "from . import " + old.split()[1], s, flags=re.M)
    p.write_text(s)
PY
