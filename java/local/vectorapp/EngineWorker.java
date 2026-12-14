package local.vectorapp;

import java.io.BufferedInputStream;
import java.io.BufferedOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.EOFException;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.util.BitSet;
import research.vector.distance.DistanceBackend;
import research.vector.index.HnswParameters;
import research.vector.search.FilterMode;
import research.vector.search.Neighbor;
import research.vector.search.QueryWorkspace;
import research.vector.search.SearchCounters;
import research.vector.search.SearchOptions;
import research.vector.search.SearchResult;
import research.vector.search.TraversalDiagnostics;
import research.vector.storage.Metadata;
import research.vector.storage.MetadataFilter;

/** Reads commands from the desktop app and owns the index on one thread. */
public final class EngineWorker {
    private static final int CREATE = 1;
    private static final int ADD = 2;
    private static final int INFO = 3;
    private static final int SEARCH = 4;
    private static final int CLOSE = 5;
    private static final int MAX_BATCH = 1024;

    private final DataInputStream input = new DataInputStream(new BufferedInputStream(System.in));
    private final DataOutputStream output = new DataOutputStream(new BufferedOutputStream(System.out));
    private HnswEngine engine;
    private QueryWorkspace workspace;
    private int dimensions;

    private EngineWorker() {}

    public static void main(String[] args) throws IOException {
        new EngineWorker().run();
    }

    private void run() throws IOException {
        try {
            boolean running = true;
            while (running) {
                int command = input.readInt();
                try {
                    running = execute(command);
                } catch (IllegalArgumentException | IllegalStateException failure) {
                    output.writeInt(1);
                    writeString(failure.getMessage());
                    running = false;
                }
                output.flush();
            }
        } catch (EOFException disconnected) {
            // closing the parent pipe releases the index through the same owning thread.
        } finally {
            if (engine != null) {
                engine.close();
            }
        }
    }

    private boolean execute(int command) throws IOException {
        switch (command) {
            case CREATE -> create();
            case ADD -> addBatch();
            case INFO -> writeInfo();
            case SEARCH -> search();
            case CLOSE -> {
                output.writeInt(0);
                return false;
            }
            default -> throw new IllegalArgumentException("Unknown worker command");
        }
        return true;
    }

    private void create() throws IOException {
        if (engine != null) {
            throw new IllegalStateException("Worker already owns an index");
        }
        int capacity = input.readInt();
        dimensions = input.readInt();
        int connections = input.readInt();
        int constructionBudget = input.readInt();
        long seed = input.readLong();
        DistanceBackend backend = input.readBoolean() ? DistanceBackend.VECTOR : DistanceBackend.SCALAR;
        HnswParameters parameters = new HnswParameters(connections, constructionBudget, seed);
        engine = new HnswEngine(capacity, dimensions, parameters, backend);
        workspace = engine.newWorkspace();
        output.writeInt(0);
    }

    private void addBatch() throws IOException {
        int count = input.readInt();
        if (count < 1 || count > MAX_BATCH) {
            throw new IllegalArgumentException("Invalid batch length");
        }
        for (int row = 0; row < count; row++) {
            float[] vector = readVector();
            int id = engine.table().size();
            engine.add(vector, new Metadata(0, 0, 0, id));
        }
        output.writeInt(0);
        output.writeInt(engine.table().size());
    }

    private float[] readVector() throws IOException {
        float[] vector = new float[dimensions];
        for (int coordinate = 0; coordinate < dimensions; coordinate++) {
            vector[coordinate] = input.readFloat();
        }
        return vector;
    }

    private void writeInfo() throws IOException {
        output.writeInt(0);
        output.writeInt(engine.table().size());
        output.writeInt(engine.graph().maxLevel());
        output.writeInt(engine.graph().entryPoint());
        output.writeLong(engine.graph().estimatedFootprintBytes());
        output.writeLong(engine.table().storage().allocatedPayloadBytes());
        output.writeLong(engine.table().metadata().allocatedPayloadBytes());
        output.writeLong(workspace.retainedEstimatedBytes());
        writeString(engine.graph().constructionChecksumSha256());
    }

    private void search() throws IOException {
        FilterMode mode = FilterMode.values()[input.readInt()];
        int neighbors = input.readInt();
        int searchBudget = input.readInt();
        int postCandidates = input.readInt();
        int workLimit = input.readInt();
        boolean instrumentation = input.readBoolean();
        float[] query = readVector();
        MetadataFilter predicate = readFilter(mode);
        SearchOptions options = new SearchOptions(neighbors, mode, predicate, searchBudget,
                postCandidates, instrumentation, workLimit);
        long started = System.nanoTime();
        SearchResult result = engine.search(query, options, workspace);
        long elapsed = System.nanoTime() - started;
        writeResult(result, elapsed);
    }

    private MetadataFilter readFilter(FilterMode mode) throws IOException {
        int maskLength = input.readInt();
        int expectedLength = mode == FilterMode.NONE ? 0 : (int) ((engine.table().size() + 7L) / 8L);
        if (maskLength != expectedLength) {
            throw new IllegalArgumentException("Invalid eligibility mask length");
        }
        if (mode == FilterMode.NONE) {
            return null;
        }
        byte[] mask = input.readNBytes(maskLength);
        if (mask.length != maskLength) {
            throw new EOFException("Incomplete eligibility mask");
        }
        BitSet eligible = BitSet.valueOf(mask);
        return (table, id) -> eligible.get(id);
    }

    private void writeResult(SearchResult result, long elapsed) throws IOException {
        output.writeInt(0);
        output.writeLong(elapsed);
        writeString(result.executedAlgorithm());
        output.writeInt(result.neighbors().size());
        for (Neighbor neighbor : result.neighbors()) {
            output.writeInt(neighbor.id());
            output.writeFloat(neighbor.distance());
        }
        writeCounters(result.counters());
        writeTraversal(result.traversal());
        output.writeLong(workspace.retainedEstimatedBytes());
    }

    private void writeCounters(SearchCounters counters) throws IOException {
        output.writeBoolean(counters != null);
        if (counters == null) {
            return;
        }
        output.writeLong(counters.distances());
        output.writeLong(counters.expandedNodes());
        output.writeLong(counters.examinedEdges());
        output.writeLong(counters.predicateChecks());
        output.writeLong(counters.queueOperations());
        output.writeLong(counters.baseDistances());
        output.writeLong(counters.upperDistances());
    }

    private void writeTraversal(TraversalDiagnostics traversal) throws IOException {
        output.writeBoolean(traversal != null);
        if (traversal == null) {
            return;
        }
        writeString(traversal.policy());
        writeString(traversal.terminationReason());
        output.writeBoolean(traversal.budgetExhausted());
        output.writeInt(traversal.baseDistances());
    }

    private void writeString(String value) throws IOException {
        byte[] bytes = value.getBytes(StandardCharsets.UTF_8);
        output.writeInt(bytes.length);
        output.write(bytes);
    }
}
