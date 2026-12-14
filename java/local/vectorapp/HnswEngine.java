package local.vectorapp;

import java.util.ArrayList;
import java.util.Objects;
import research.vector.distance.DistanceBackend;
import research.vector.distance.DistanceComputer;
import research.vector.distance.QueryDistances;
import research.vector.distance.ScalarL2;
import research.vector.distance.VectorL2;
import research.vector.index.HnswIndex;
import research.vector.index.HnswParameters;
import research.vector.search.FilterMode;
import research.vector.search.Neighbor;
import research.vector.search.QueryWorkspace;
import research.vector.search.SearchOptions;
import research.vector.search.SearchResult;
import research.vector.storage.Metadata;
import research.vector.storage.VectorTable;

/** product-owned float32 HNSW lifecycle and original fixed-candidate POST dispatch. */
public final class HnswEngine implements AutoCloseable {
    private final VectorTable table;
    private final HnswIndex graph;
    private final DistanceComputer distances;
    private final DistanceBackend backend;
    private boolean failed;
    private boolean closed;

    public HnswEngine(
            int capacity, int dimensions, HnswParameters parameters, DistanceBackend backend) {
        Objects.requireNonNull(parameters);
        this.backend = Objects.requireNonNull(backend);
        table = new VectorTable(capacity, dimensions);
        try {
            var construction = new VectorL2(table.heapStorage());
            distances = backend == DistanceBackend.VECTOR ? construction : new ScalarL2(table.heapStorage());
            graph = new HnswIndex(table, construction, parameters);
        } catch (RuntimeException | Error failure) {
            table.close();
            throw failure;
        }
    }

    public int add(float[] vector, Metadata metadata) {
        checkHealthy();
        int id = table.append(vector, metadata);
        try {
            graph.insert(id);
        } catch (RuntimeException | Error failure) {
            failed = true;
            throw new IllegalStateException("Index insertion failed; discard this engine", failure);
        }
        return id;
    }

    public SearchResult search(float[] query, SearchOptions options, QueryWorkspace workspace) {
        checkHealthy();
        QueryDistances prepared = distances.prepare(query);
        if (options.filterMode() != FilterMode.POST) {
            return graph.search(prepared, options, workspace);
        }
        var graphOptions = new SearchOptions(
                options.k() == 0 ? 0 : options.postCandidates(),
                FilterMode.NONE,
                null,
                options.efSearch(),
                0,
                options.instrumentation());
        SearchResult candidates = graph.searchCandidates(prepared, graphOptions, workspace);
        var eligible = new ArrayList<Neighbor>();
        for (Neighbor candidate : candidates.neighbors()) {
            workspace.predicate();
            boolean matches = table.isLive(candidate.id())
                    && options.filter().test(table.metadata(), candidate.id());
            if (matches && eligible.size() < options.k()) {
                eligible.add(candidate);
            }
        }
        return new SearchResult(eligible, "hnsw_post_filter", workspace.counters());
    }

    private void checkHealthy() {
        table.checkAccess();
        if (closed) {
            throw new IllegalStateException("Engine is closed");
        }
        if (failed) {
            throw new IllegalStateException("Engine invalid after insertion failure");
        }
    }

    public QueryWorkspace newWorkspace() {
        checkHealthy();
        return new QueryWorkspace(table.storage().capacity());
    }

    public VectorTable table() {
        return table;
    }

    public HnswIndex graph() {
        return graph;
    }

    public DistanceComputer distances() {
        checkHealthy();
        return distances;
    }

    public DistanceBackend distanceBackend() {
        return backend;
    }

    @Override
    public void close() {
        table.close();
        closed = true;
    }
}
