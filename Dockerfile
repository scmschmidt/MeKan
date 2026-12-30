# MeKan container image, for rootless Podman (see README.md, "Running in a container").
#
# The image holds only the program. The board data live in the volume /data,
# never in the image. All packages come from the Tumbleweed repository.
#
# Build:  podman build -t localhost/mekan:latest .
# Run:    podman run --rm --network=host --tz=local \
#           -v ~/mekan-board:/data:Z localhost/mekan:latest

FROM registry.opensuse.org/opensuse/tumbleweed:latest

RUN zypper --non-interactive install --no-recommends \
        python314 python314-Flask python314-PyYAML python314-Markdown \
    && zypper clean --all

# The program, copied by name, so nothing else from the source tree (data,
# exports, tests) can end up in the image.
WORKDIR /app
COPY mekan.py files.py store.py render.py web.py wekan_import.py /app/
COPY templates/ /app/templates/
COPY static/ /app/static/

# The working directory. Mount a host directory here.
VOLUME /data

# With --network=host, MeKan listens on the host's loopback address, so the
# Host check stays on. Override the arguments to change address or port.
ENTRYPOINT ["/usr/bin/python3.14", "/app/mekan.py", "/data"]
CMD ["--host", "127.0.0.1", "--port", "8085"]
