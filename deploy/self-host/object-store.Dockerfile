# The bundled object store (`minio`) and its client (`mc`), built from upstream source because no
# pinned upstream image can be pulled from Docker Hub. Both upstream repositories are archived, so
# these builds get no security fixes; docker-compose.yml publishes the store on loopback by default.
#
# Each version pins one upstream commit, which Go verifies against its checksum database. The
# `-X` values give the binary the release name that a plain `go install` leaves out.

FROM golang:1.27-alpine AS build-base
ENV CGO_ENABLED=0

# RELEASE.2025-10-15T17-29-55Z
FROM build-base AS build-minio
RUN p=github.com/minio/minio/cmd && go install -trimpath -ldflags "-s -w \
    -X $p.Version=2025-10-15T17:29:55Z -X $p.ReleaseTag=RELEASE.2025-10-15T17-29-55Z \
    -X $p.CopyrightYear=2025 -X $p.CommitID=9e49d5e7a648f00e26f2246f4dc28e6b07f8c84a \
    -X $p.ShortCommitID=9e49d5e7a648" \
    github.com/minio/minio@v0.0.0-20251015172955-9e49d5e7a648

# RELEASE.2025-08-13T08-35-41Z
FROM build-base AS build-mc
RUN p=github.com/minio/mc/cmd && go install -trimpath -ldflags "-s -w \
    -X $p.Version=2025-08-13T08:35:41Z -X $p.ReleaseTag=RELEASE.2025-08-13T08-35-41Z \
    -X $p.CopyrightYear=2025 -X $p.CommitID=7394ce0dd2a80935aded936b09fa12cbb3cb8096 \
    -X $p.ShortCommitID=7394ce0dd2a8" \
    github.com/minio/mc@v0.0.0-20250813083541-7394ce0dd2a8

FROM alpine:3.23 AS mc
COPY --from=build-mc /go/bin/mc /usr/local/bin/mc
ENTRYPOINT ["mc"]

FROM alpine:3.23 AS minio
COPY --from=build-minio /go/bin/minio /usr/local/bin/minio
EXPOSE 9000
ENTRYPOINT ["minio"]
