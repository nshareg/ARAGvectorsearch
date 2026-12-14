package research.vector.search;

import java.util.Arrays;
import research.vector.distance.QueryDistances;
import research.vector.storage.MetadataFilter;
import research.vector.storage.VectorTable;

/** exclusively owned by one caller; reusable across sequential queries, including after insertion. */
public final class QueryWorkspace {
    private static final long RETAINED_WORKSPACE_OVERHEAD_BYTES = 128L;
    private static final long BOXED_NEIGHBOR_ENTRY_BYTES = 40L;
    private static final long ELIGIBILITY_ARRAY_OVERHEAD_BYTES = 16L;

    private int[] visited;
    private boolean[] eligible;
    private int epoch;
    private boolean instrumented;
    private long distances;
    private long expanded;
    private long edges;
    private long predicates;
    private long queue;
    private long baseDistances;
    private long upperDistances;
    private long exactRerankDistances;
    private boolean baseLayer;
    private int peakQueueEntries;
    private int peakRerankQueueEntries;
    private long peakPrimitiveQueueBytes;

    public QueryWorkspace(int capacity) {
        if (capacity < 0) {
            throw new IllegalArgumentException("Negative workspace capacity");
        }
        visited = new int[capacity];
    }

    public void reset(boolean enabled) {
        instrumented = enabled;
        distances = 0;
        expanded = 0;
        edges = 0;
        predicates = 0;
        queue = 0;
        baseDistances = 0;
        upperDistances = 0;
        exactRerankDistances = 0;
        baseLayer = false;
    }

    public void beginLayer(int capacity) {
        if (visited.length < capacity) {
            visited = new int[capacity];
        }
        if (epoch == Integer.MAX_VALUE) {
            Arrays.fill(visited, 0);
            epoch = 0;
        }
        epoch++;
    }

    public boolean visit(int id) {
        if (visited[id] == epoch) {
            return false;
        }
        visited[id] = epoch;
        return true;
    }

    public boolean visited(int id) {
        return visited[id] == epoch;
    }

    /** rebuild for every query so insertion, deletion and predicate changes cannot leave stale IDs. */
    public int prepareEligibility(VectorTable table, MetadataFilter filter) {
        if (eligible == null || eligible.length < table.size()) {
            eligible = new boolean[table.size()];
        }
        int count = 0;
        for (int id = 0; id < table.size(); id++) {
            boolean matches = false;
            if (table.isLive(id)) {
                predicate();
                matches = filter.test(table.metadata(), id);
            }
            eligible[id] = matches;
            if (matches) {
                count++;
            }
        }
        return count;
    }

    public boolean isEligible(int id) {
        return eligible[id];
    }

    public void startBase() {
        if (instrumented) {
            baseLayer = true;
        }
    }

    public float score(QueryDistances scorer, int id) {
        if (instrumented) {
            distances++;
            if (baseLayer) {
                baseDistances++;
            } else {
                upperDistances++;
            }
        }
        return scorer.score(id);
    }

    public float scoreRerank(QueryDistances scorer, int id) {
        if (instrumented) {
            distances++;
            exactRerankDistances++;
        }
        return scorer.score(id);
    }

    public void expanded() {
        if (instrumented) {
            expanded++;
        }
    }

    public void edge() {
        if (instrumented) {
            edges++;
        }
    }

    public void predicate() {
        if (instrumented) {
            predicates++;
        }
    }

    public void queue() {
        if (instrumented) {
            queue++;
        }
    }

    public void observeQueues(int entries) {
        peakQueueEntries = Math.max(peakQueueEntries, entries);
    }

    public void observePrimitiveQueues(PrimitiveNeighborHeap frontier, PrimitiveNeighborHeap best) {
        long bytes = frontier.estimatedBytes()
                + best.estimatedBytes()
                + BOXED_NEIGHBOR_ENTRY_BYTES * best.size();
        peakPrimitiveQueueBytes = Math.max(peakPrimitiveQueueBytes, bytes);
    }

    public void observeRerankQueues(int entries) {
        peakRerankQueueEntries = Math.max(peakRerankQueueEntries, entries);
    }

    public SearchCounters counters() {
        return instrumented
                ? new SearchCounters(
                        distances,
                        expanded,
                        edges,
                        predicates,
                        queue,
                        baseDistances,
                        upperDistances,
                        exactRerankDistances)
                : null;
    }

    public long retainedEstimatedBytes() {
        return RETAINED_WORKSPACE_OVERHEAD_BYTES + (long) Integer.BYTES * visited.length
                + (eligible == null ? 0 : ELIGIBILITY_ARRAY_OVERHEAD_BYTES + eligible.length);
    }

    /** additional rerank heaps, included once in estimatedBytes; sequential-query high-water estimate. */
    public long rerankEstimatedBytes() {
        return BOXED_NEIGHBOR_ENTRY_BYTES * peakRerankQueueEntries;
    }

    public long estimatedBytes() {
        return retainedEstimatedBytes()
                + Math.max(
                        BOXED_NEIGHBOR_ENTRY_BYTES * peakQueueEntries, peakPrimitiveQueueBytes)
                + rerankEstimatedBytes();
    }
}
