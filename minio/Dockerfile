FROM golang:1.24 AS builder

RUN go install github.com/minio/minio@latest

FROM debian:bookworm-slim

COPY --from=builder /go/bin/minio /usr/local/bin/minio

VOLUME ["/data"]
ENTRYPOINT ["minio"]
CMD ["server", "/data", "--console-address", ":9001"]
