# Keeps the clock of the kernel this node runs on in step with public NTP servers, whatever the
# machine: the Docker Desktop VM on Windows or Linux, or a Linux host. Cassandra orders writes by
# timestamp and drops writes older than its 2 s write timeout, so nodes must agree to well under a
# second.
# cturra/ntp is Alpine with chrony 4.6.1, pinned by digest. Only its chrony is used, not its
# server setup.
FROM cturra/ntp@sha256:7224d4e7c7833aabbcb7dd70c46c8a8dcccda365314c6db047b9b10403ace3bc

COPY chrony.conf /etc/chrony/chrony.conf
COPY clock-healthy.sh /usr/local/bin/clock-healthy

# Foreground, logging to stderr, as root with only CAP_SYS_TIME (see node.yml). TIME_SYNC_ARGS=-x watches the clock without setting it.
ENTRYPOINT ["sh", "-c", "exec chronyd -d -u root -f /etc/chrony/chrony.conf $TIME_SYNC_ARGS"]
USER root
HEALTHCHECK --interval=30s --timeout=5s --start-period=60s CMD ["clock-healthy"]
