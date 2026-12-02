# The stock Cassandra image, rebuilt under the project's name so the images workflow can publish
# it beside the others, pinned to the same commit.
FROM cassandra:5.0.9

# Replicas drop a write when the coordinator's timestamp says it is older than the write timeout
# (2 s). Nodes on different machines can disagree by a few seconds: Docker Desktop on Windows copies
# the host's clock into its VM, so a container cannot correct it. With this off, a replica times a
# write from when it arrives, as if forwarded instantly, so clock skew no longer drops writes.
RUN printf '\ninternode_timeout: false\n' >> /etc/cassandra/cassandra.yaml
