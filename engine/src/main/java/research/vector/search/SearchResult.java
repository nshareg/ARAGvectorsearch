package research.vector.search;

import java.util.List;

/** detached HNSW neighbors with optional work counters and traversal diagnostics. */
public record SearchResult(
        List<Neighbor> neighbors,
        String executedAlgorithm,
        SearchCounters counters,
        TraversalDiagnostics traversal) {
    public SearchResult(
            List<Neighbor> neighbors, String executedAlgorithm, SearchCounters counters) {
        this(neighbors, executedAlgorithm, counters, null);
    }

    public SearchResult {
        neighbors = List.copyOf(neighbors);
    }
}
