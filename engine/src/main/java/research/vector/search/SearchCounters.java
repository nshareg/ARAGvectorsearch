package research.vector.search;

public record SearchCounters(
        long distances,
        long expandedNodes,
        long examinedEdges,
        long predicateChecks,
        long queueOperations,
        long baseDistances,
        long upperDistances,
        long exactRerankDistances) {
    public SearchCounters(
            long distances,
            long expandedNodes,
            long examinedEdges,
            long predicateChecks,
            long queueOperations,
            long baseDistances,
            long upperDistances) {
        this(
                distances,
                expandedNodes,
                examinedEdges,
                predicateChecks,
                queueOperations,
                baseDistances,
                upperDistances,
                0);
    }

    public SearchCounters(
            long distances,
            long expandedNodes,
            long examinedEdges,
            long predicateChecks,
            long queueOperations) {
        this(distances, expandedNodes, examinedEdges, predicateChecks, queueOperations, 0, 0);
    }
}
