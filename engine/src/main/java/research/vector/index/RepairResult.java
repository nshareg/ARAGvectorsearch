package research.vector.index;

/**
 * detached statistics for one explicit pass. Workspace is a model, not measured peak allocation.
 * pre-publication duration includes validation, staging, scoring and fingerprints. Benchmark complete
 * call duration separately includes the final allocation-free publication loop.
 */
public record RepairResult(
        String policy,
        long processedLists,
        long affectedLists,
        long changedLists,
        long uniqueCandidates,
        long addedEdges,
        long removedEdges,
        long retainedDeletedLinks,
        long prePublicationDurationNs,
        long temporaryWorkspaceEstimatedBytes,
        String beforeTopologySha256,
        String afterTopologySha256) {}
