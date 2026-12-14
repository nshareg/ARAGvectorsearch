package research.vector.index;

import java.nio.ByteBuffer;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Comparator;
import java.util.HashSet;
import java.util.HexFormat;
import java.util.List;
import java.util.Objects;
import java.util.PriorityQueue;
import java.util.Random;
import java.util.Set;
import java.util.function.IntConsumer;
import research.vector.distance.QueryDistances;
import research.vector.distance.DistanceComputer;
import research.vector.search.FilterMode;
import research.vector.search.Neighbor;
import research.vector.search.PrimitiveNeighborHeap;
import research.vector.search.QueryWorkspace;
import research.vector.search.SearchOptions;
import research.vector.search.SearchResult;
import research.vector.search.TraversalDiagnostics;
import research.vector.storage.VectorTable;

/** malkov–Yashunin algorithms 1, 2, 4, 5. No candidate extension; keep pruned connections. */
public final class HnswIndex implements VectorIndex {
    public static final String PRE_FILTER_POLICY = "allow-list-eligible-bound-v1";
    public static final String TRAVERSAL_POLICY = "eligible-bound-v1";
    public static final String REPAIR_POLICY = "bypass-deleted-v1";

    private static final long REPAIR_CANDIDATE_BASE_OVERHEAD_BYTES = 512L;
    private static final long REPAIR_POOL_ENTRY_OVERHEAD_BYTES = 160L;
    private static final long REPAIR_DEGREE_SLOT_OVERHEAD_BYTES = 16L;
    private static final long REPAIR_CLONED_NODE_BASE_BYTES = 32L;
    private static final long REPAIR_CLONED_LAYER_REF_BYTES = 12L;
    private static final long REPAIR_STAGED_LIST_OVERHEAD_BYTES = 112L;
    private static final long REPAIR_FIXED_WORKSPACE_OVERHEAD_BYTES = 8704L;
    private static final long REPAIR_OVERLAY_SLOT_OVERHEAD_BYTES = 16L;
    private static final long FOOTPRINT_INDEX_OBJECT_OVERHEAD_BYTES = 256L;
    private static final long FOOTPRINT_OUTER_SLOT_OVERHEAD_BYTES = 16L;
    private static final long FOOTPRINT_NODE_ARRAY_OVERHEAD_BYTES = 32L;
    private static final long FOOTPRINT_LAYER_ARRAY_OVERHEAD_BYTES = 24L;
    private static final int CHECKSUM_BUFFER_CAPACITY_BYTES = 8192;

    private final VectorTable table;
    // construction only. Query search receives its selected, query-local scorer through search().
    private final DistanceComputer distances;
    private final HnswParameters parameters;
    private final Random levelsRandom;
    private final int[][][] links;
    private final int[][] counts;
    private final int[] levels;
    private final QueryWorkspace insertionWorkspace;
    private int entryPoint = -1;
    private int maxLevel = -1;
    private int size;

    public HnswIndex(VectorTable table, DistanceComputer distances, HnswParameters parameters) {
        this.table = table;
        this.distances = distances;
        this.parameters = parameters;
        levelsRandom = new Random(parameters.seed());
        int capacity = table.storage().capacity();
        links = new int[capacity][][];
        counts = new int[capacity][];
        levels = new int[capacity];
        insertionWorkspace = new QueryWorkspace(capacity);
    }

    public void insert(int id) {
        if (id != size || id >= table.size()) {
            throw new IllegalArgumentException("HNSW requires sequential stored IDs");
        }
        // 1-nextDouble is in (0,1], so log is always finite; StrictMath stabilizes level generation.
        double levelSample = -StrictMath.log(1.0 - levelsRandom.nextDouble())
                / StrictMath.log(parameters.m());
        int level = (int) levelSample;
        levels[id] = level;
        links[id] = new int[level + 1][];
        counts[id] = new int[level + 1];
        for (int layer = 0; layer <= level; layer++) {
            links[id][layer] = new int[degreeCapacity(layer)];
        }
        if (entryPoint < 0) {
            entryPoint = id;
            maxLevel = level;
            size++;
            return;
        }
        QueryDistances query = other -> distances.between(id, other);
        insertionWorkspace.reset(false);
        Neighbor entry = new Neighbor(entryPoint, query.score(entryPoint));
        for (int layer = maxLevel; layer > level; layer--) {
            entry = greedy(query, entry, layer, insertionWorkspace);
        }
        List<Neighbor> entries = List.of(entry);
        for (int layer = Math.min(level, maxLevel); layer >= 0; layer--) {
            List<Neighbor> candidates = searchLayer(
                    query, entries, parameters.efConstruction(), layer, insertionWorkspace);
            int[] selected = selectNeighbors(candidates, parameters.m());
            for (int neighbor : selected) {
                addLink(id, neighbor, layer);
                addLink(neighbor, id, layer);
            }
            entries = candidates;
        }
        if (level > maxLevel) {
            maxLevel = level;
            entryPoint = id;
        }
        size++;
    }

    private Neighbor greedy(
            QueryDistances query, Neighbor entry, int layer, QueryWorkspace workspace) {
        boolean changed;
        do {
            changed = false;
            int current = entry.id();
            workspace.expanded();
            for (int i = 0; i < counts[current][layer]; i++) {
                workspace.edge();
                int id = links[current][layer][i];
                float score = workspace.score(query, id);
                if (score < entry.distance()
                        || (score == entry.distance() && id < entry.id())) {
                    entry = new Neighbor(id, score);
                    changed = true;
                }
            }
        } while (changed);
        return entry;
    }

    private List<Neighbor> searchLayer(
            QueryDistances query,
            List<Neighbor> entries,
            int ef,
            int layer,
            QueryWorkspace workspace) {
        workspace.beginLayer(table.storage().capacity());
        var frontier = new PriorityQueue<Neighbor>();
        var best = new PriorityQueue<Neighbor>(Comparator.reverseOrder());
        for (Neighbor entry : entries) {
            if (workspace.visit(entry.id())) {
                admitBoxedCandidate(frontier, best, entry, ef, workspace);
            }
        }
        workspace.observeQueues(frontier.size() + best.size());
        while (!frontier.isEmpty()) {
            Neighbor current = frontier.poll();
            workspace.queue();
            if (best.size() >= ef && current.distance() > best.element().distance()) {
                break;
            }
            workspace.expanded();
            int id = current.id();
            for (int i = 0; i < counts[id][layer]; i++) {
                workspace.edge();
                int next = links[id][layer][i];
                if (!workspace.visit(next)) {
                    continue;
                }
                float score = workspace.score(query, next);
                Neighbor worst = best.peek();
                if (best.size() < ef
                        || score < worst.distance()
                        || (score == worst.distance() && next < worst.id())) {
                    admitBoxedCandidate(
                            frontier, best, new Neighbor(next, score), ef, workspace);
                    workspace.observeQueues(frontier.size() + best.size());
                }
            }
        }
        var ordered = new ArrayList<>(best);
        ordered.sort(null);
        return ordered;
    }

    private static void admitBoxedCandidate(
            PriorityQueue<Neighbor> frontier,
            PriorityQueue<Neighbor> best,
            Neighbor candidate,
            int ef,
            QueryWorkspace workspace) {
        frontier.add(candidate);
        best.add(candidate);
        workspace.queue();
        workspace.queue();
        if (best.size() > ef) {
            best.poll();
            workspace.queue();
        }
    }

    private int[] selectNeighbors(List<Neighbor> candidates, int maximum) {
        var ordered = new ArrayList<>(candidates);
        ordered.sort(null);
        int[] selected = new int[Math.min(maximum, ordered.size())];
        var pruned = new ArrayList<Neighbor>();
        int used = 0;
        for (Neighbor candidate : ordered) {
            if (used == maximum) {
                break;
            }
            if (isDiverse(candidate, selected, used)) {
                selected[used++] = candidate.id();
            } else {
                pruned.add(candidate);
            }
        }
        // keepPrunedConnections=true: fill unused slots in nearest-first order.
        for (Neighbor candidate : pruned) {
            if (used == selected.length) {
                break;
            }
            selected[used++] = candidate.id();
        }
        return Arrays.copyOf(selected, used);
    }

    private boolean isDiverse(Neighbor candidate, int[] selected, int used) {
        for (int i = 0; i < used; i++) {
            if (distances.between(candidate.id(), selected[i]) <= candidate.distance()) {
                return false;
            }
        }
        return true;
    }

    private void addLink(int source, int target, int layer) {
        if (source == target) {
            throw new IllegalStateException("Self-link");
        }
        int count = counts[source][layer];
        int[] neighbors = links[source][layer];
        for (int i = 0; i < count; i++) {
            if (neighbors[i] == target) {
                return;
            }
        }
        if (count < neighbors.length) {
            neighbors[count] = target;
            counts[source][layer]++;
            return;
        }
        var candidates = new ArrayList<Neighbor>(count + 1);
        for (int i = 0; i < count; i++) {
            candidates.add(new Neighbor(neighbors[i], distances.between(source, neighbors[i])));
        }
        candidates.add(new Neighbor(target, distances.between(source, target)));
        int[] selected = selectNeighbors(candidates, neighbors.length);
        System.arraycopy(selected, 0, neighbors, 0, selected.length);
        counts[source][layer] = selected.length;
    }

    private record StagedList(int id, int layer, int[] neighbors, int count) {}

    private static final class RepairAccumulator {
        // A shallow overlay suffices: original arrays are never written during proposal/scoring.
        final int[][][] proposed;
        final int[][] proposedCounts;
        final List<StagedList> staged = new ArrayList<>();
        long processed;
        long affected;
        long candidatesTotal;
        long added;
        long removed;
        long retainedDead;
        long stagedBytes;
        long candidatePeak;

        RepairAccumulator(int[][][] links, int[][] counts) {
            this.proposed = links.clone();
            this.proposedCounts = counts.clone();
        }
    }

    /** all reads precede publication; only the engine can invoke mutation. No concurrent access. */
    public RepairResult repairDeletedNeighbors(
            Runnable stagingCheckpoint, Runnable scoringCheckpoint) {
        long start = System.nanoTime();
        String before = topologyChecksumSha256();
        var acc = new RepairAccumulator(links, counts);
        for (int id = 0; id < size; id++) {
            for (int layer = 0; layer <= levels[id]; layer++) {
                validateList(id, layer);
            }
            if (!table.isLive(id)) {
                continue;
            }
            for (int layer = 0; layer <= levels[id]; layer++) {
                repairNodeLayer(id, layer, acc, stagingCheckpoint, scoringCheckpoint);
            }
        }
        String after = topologyChecksumSha256(acc.proposed, acc.proposedCounts);
        long workspaceBytes = REPAIR_FIXED_WORKSPACE_OVERHEAD_BYTES
                + REPAIR_OVERLAY_SLOT_OVERHEAD_BYTES * links.length
                + acc.stagedBytes
                + acc.candidatePeak;
        var result = new RepairResult(
                REPAIR_POLICY,
                acc.processed,
                acc.affected,
                acc.staged.size(),
                acc.candidatesTotal,
                acc.added,
                acc.removed,
                acc.retainedDead,
                System.nanoTime() - start,
                workspaceBytes,
                before,
                after);
        // last fallible operation; even detached result/hash allocation is complete.
        stagingCheckpoint.run();
        publishStagedRepairs(acc.staged);
        return result;
    }

    private void repairNodeLayer(
            int id,
            int layer,
            RepairAccumulator acc,
            Runnable stagingCheckpoint,
            Runnable scoringCheckpoint) {
        acc.processed++;
        int degree = counts[id][layer];
        int[] original = links[id][layer];
        if (!hasDeadNeighbor(original, degree)) {
            return;
        }
        acc.affected++;
        Set<Integer> pool = collectRepairPool(id, layer, original, degree);
        List<Neighbor> candidates = scoreRepairCandidates(pool, id, scoringCheckpoint);
        acc.candidatesTotal += candidates.size();
        // hash entries, boxed IDs, Neighbor records, sort/pruned references, arrays and wrappers.
        long layerPeak = REPAIR_CANDIDATE_BASE_OVERHEAD_BYTES
                + REPAIR_POOL_ENTRY_OVERHEAD_BYTES * pool.size()
                + REPAIR_DEGREE_SLOT_OVERHEAD_BYTES * degreeCapacity(layer);
        acc.candidatePeak = Math.max(acc.candidatePeak, layerPeak);
        int[] selected = selectNeighbors(candidates, degreeCapacity(layer));
        int used = selected.length;
        int[] replacement = Arrays.copyOf(selected, degreeCapacity(layer));
        used = padWithDeadNeighbors(replacement, used, original, degree);
        stageLayerRepair(id, layer, original, degree, replacement, used, acc, stagingCheckpoint);
    }

    private boolean hasDeadNeighbor(int[] neighbors, int degree) {
        for (int i = 0; i < degree; i++) {
            if (!table.isLive(neighbors[i])) {
                return true;
            }
        }
        return false;
    }

    private Set<Integer> collectRepairPool(int id, int layer, int[] original, int degree) {
        var pool = new HashSet<Integer>();
        for (int i = 0; i < degree; i++) {
            int neighbor = original[i];
            if (table.isLive(neighbor)) {
                pool.add(neighbor);
            } else {
                addLiveTwoHopNeighbors(neighbor, layer, pool);
            }
        }
        pool.remove(id);
        return pool;
    }

    private void addLiveTwoHopNeighbors(int deadNeighbor, int layer, Set<Integer> pool) {
        validateList(deadNeighbor, layer);
        for (int j = 0; j < counts[deadNeighbor][layer]; j++) {
            int next = links[deadNeighbor][layer][j];
            if (table.isLive(next)) {
                pool.add(next);
            }
        }
    }

    private List<Neighbor> scoreRepairCandidates(
            Set<Integer> pool, int id, Runnable scoringCheckpoint) {
        var candidates = new ArrayList<Neighbor>(pool.size());
        for (int candidate : pool) {
            scoringCheckpoint.run();
            candidates.add(new Neighbor(candidate, distances.between(id, candidate)));
        }
        return candidates;
    }

    private int padWithDeadNeighbors(int[] replacement, int used, int[] original, int degree) {
        for (int i = 0; used < degree && i < degree; i++) {
            if (!table.isLive(original[i])) {
                replacement[used++] = original[i];
            }
        }
        return used;
    }

    private void stageLayerRepair(
            int id,
            int layer,
            int[] original,
            int degree,
            int[] replacement,
            int used,
            RepairAccumulator acc,
            Runnable stagingCheckpoint) {
        for (int i = 0; i < used; i++) {
            if (!table.isLive(replacement[i])) {
                acc.retainedDead++;
            }
        }
        boolean same = used == degree
                && Arrays.equals(original, 0, degree, replacement, 0, used);
        if (same) {
            return;
        }
        acc.removed += countMissing(original, degree, replacement, used);
        acc.added += countMissing(replacement, used, original, degree);
        if (acc.proposed[id] == links[id]) {
            acc.proposed[id] = links[id].clone();
            acc.proposedCounts[id] = counts[id].clone();
            acc.stagedBytes += REPAIR_CLONED_NODE_BASE_BYTES
                    + REPAIR_CLONED_LAYER_REF_BYTES * links[id].length;
        }
        acc.proposed[id][layer] = replacement;
        acc.proposedCounts[id][layer] = used;
        acc.staged.add(new StagedList(id, layer, replacement, used));
        acc.stagedBytes += REPAIR_STAGED_LIST_OVERHEAD_BYTES
                + (long) Integer.BYTES * replacement.length;
        stagingCheckpoint.run();
    }

    private static long countMissing(
            int[] source, int sourceCount, int[] target, int targetCount) {
        long missing = 0;
        for (int i = 0; i < sourceCount; i++) {
            if (!contains(target, targetCount, source[i])) {
                missing++;
            }
        }
        return missing;
    }

    private void publishStagedRepairs(List<StagedList> staged) {
        for (int i = 0; i < staged.size(); i++) {
            StagedList list = staged.get(i);
            links[list.id()][list.layer()] = list.neighbors();
            counts[list.id()][list.layer()] = list.count();
        }
    }

    private static boolean contains(int[] list, int count, int value) {
        for (int i = 0; i < count; i++) {
            if (list[i] == value) {
                return true;
            }
        }
        return false;
    }

    private void validateList(int id, int layer) {
        int count = counts[id][layer];
        int[] list = links[id][layer];
        if (list.length != degreeCapacity(layer) || count < 0 || count > list.length) {
            throw new IllegalStateException("Invalid graph degree");
        }
        for (int i = 0; i < count; i++) {
            int next = list[i];
            if (next < 0 || next >= size || next == id || levels[next] < layer) {
                throw new IllegalStateException("Invalid graph edge");
            }
            for (int j = 0; j < i; j++) {
                if (list[j] == next) {
                    throw new IllegalStateException("Duplicate graph edge");
                }
            }
        }
    }

    @Override
    public SearchResult search(
            QueryDistances query, SearchOptions options, QueryWorkspace workspace) {
        return search(query, options, workspace, true);
    }

    /** original top-L prefix for POST: deleted candidates consume the fixed prefix budget. */
    public SearchResult searchCandidates(
            QueryDistances query, SearchOptions options, QueryWorkspace workspace) {
        return search(query, options, workspace, false);
    }

    private SearchResult search(
            QueryDistances query,
            SearchOptions options,
            QueryWorkspace workspace,
            boolean liveResults) {
        boolean traversal = options.filterMode() == FilterMode.TRAVERSAL;
        boolean pre = options.filterMode() == FilterMode.PRE;
        if ((!traversal && !pre && options.filterMode() != FilterMode.NONE)
                || options.efSearch() < Math.max(1, options.k())
                || options.nprobe() != 0) {
            throw new IllegalArgumentException(
                    "Graph search requires NONE/PRE/TRAVERSAL and efSearch >= max(1,k)");
        }
        workspace.reset(options.instrumentation());
        if (size == 0 || options.k() == 0) {
            return traversal
                    ? traversalResult(
                            List.of(),
                            options.k(),
                            workspace,
                            size == 0 ? "empty_index" : "zero_k",
                            0)
                    : new SearchResult(List.of(), pre ? "hnsw_pre_filter" : "hnsw", workspace.counters());
        }
        // mask preparation is part of the query, before any graph scoring. No exact scoring fallback.
        if (pre && workspace.prepareEligibility(table, options.filter()) == 0) {
            return new SearchResult(List.of(), "hnsw_pre_filter", workspace.counters());
        }
        Neighbor entry = new Neighbor(entryPoint, workspace.score(query, entryPoint));
        for (int layer = maxLevel; layer > 0; layer--) {
            entry = greedy(query, entry, layer, workspace);
        }
        workspace.startBase();
        if (traversal || pre) {
            return searchEligibleLayer(query, entry.id(), options, workspace);
        }
        var found = searchQueryLayer(query, entry, options.efSearch(), workspace);
        if (liveResults) {
            found.removeIf(neighbor -> !table.isLive(neighbor.id()));
        }
        List<Neighbor> topK = found.subList(0, Math.min(options.k(), found.size()));
        return new SearchResult(topK, "hnsw", workspace.counters());
    }

    private List<Neighbor> searchQueryLayer(
            QueryDistances query, Neighbor entry, int ef, QueryWorkspace workspace) {
        workspace.beginLayer(table.storage().capacity());
        var frontier = new PrimitiveNeighborHeap(false);
        var best = new PrimitiveNeighborHeap(true);
        workspace.visit(entry.id());
        admitPrimitiveCandidate(
                frontier, best, entry.id(), entry.distance(), ef, workspace);
        while (!frontier.isEmpty()) {
            int id = frontier.firstId();
            float distance = frontier.firstDistance();
            frontier.removeFirst();
            workspace.queue();
            if (best.size() >= ef && distance > best.firstDistance()) {
                break;
            }
            workspace.expanded();
            for (int position = 0; position < counts[id][0]; position++) {
                workspace.edge();
                int next = links[id][0][position];
                if (!workspace.visit(next)) {
                    continue;
                }
                float score = workspace.score(query, next);
                if (best.size() < ef
                        || score < best.firstDistance()
                        || (score == best.firstDistance() && next < best.firstId())) {
                    admitPrimitiveCandidate(frontier, best, next, score, ef, workspace);
                }
            }
        }
        var ordered = best.neighbors();
        ordered.sort(null);
        return ordered;
    }

    private static void admitPrimitiveCandidate(
            PrimitiveNeighborHeap frontier,
            PrimitiveNeighborHeap best,
            int id,
            float distance,
            int ef,
            QueryWorkspace workspace) {
        frontier.add(id, distance);
        best.add(id, distance);
        workspace.queue();
        workspace.queue();
        if (best.size() > ef) {
            best.removeFirst();
            workspace.queue();
        }
        workspace.observePrimitiveQueues(frontier, best);
    }

    /** shared eligible-result bound: PRE uses a prepared mask; TRAVERSAL evaluates and caps work online. */
    private SearchResult searchEligibleLayer(
            QueryDistances query, int entry, SearchOptions options, QueryWorkspace workspace) {
        workspace.beginLayer(table.storage().capacity());
        boolean pre = options.filterMode() == FilterMode.PRE;
        var frontier = new PrimitiveNeighborHeap(false);
        var eligible = new PrimitiveNeighborHeap(true);
        workspace.visit(entry);
        float initial = workspace.score(query, entry);
        int baseDistances = 1; // required bookkeeping, independent of optional counters.
        frontier.add(entry, initial);
        workspace.queue();
        if (matchesFilter(entry, pre, options, workspace)) {
            eligible.add(entry, initial);
            workspace.queue();
        }
        workspace.observePrimitiveQueues(frontier, eligible);
        while (!frontier.isEmpty()) {
            if (eligible.size() == options.efSearch()
                    && frontier.firstDistance() > eligible.firstDistance()) {
                return filteredResult(
                        eligible.neighbors(),
                        options,
                        workspace,
                        "eligible_bound",
                        baseDistances);
            }
            int current = frontier.firstId();
            frontier.removeFirst();
            workspace.queue();
            workspace.expanded();
            for (int i = 0; i < counts[current][0]; i++) {
                workspace.edge();
                int next = links[current][0][i];
                if (workspace.visited(next)) {
                    continue;
                }
                // A cap reached at natural completion is not exhaustion. Stop only when it blocks a new score.
                if (!pre && baseDistances == options.maxBaseDistances()) {
                    return filteredResult(
                            eligible.neighbors(),
                            options,
                            workspace,
                            "work_limit",
                            baseDistances);
                }
                workspace.visit(next);
                float score = workspace.score(query, next);
                PrimitiveNeighborHeap.validate(next, score);
                baseDistances++;
                boolean matches = matchesFilter(next, pre, options, workspace);
                admitEligibleCandidate(
                        frontier, eligible, next, score, matches, options.efSearch(), workspace);
            }
        }
        return filteredResult(
                eligible.neighbors(), options, workspace, "frontier_exhausted", baseDistances);
    }

    private boolean matchesFilter(
            int id, boolean pre, SearchOptions options, QueryWorkspace workspace) {
        if (pre) {
            return workspace.isEligible(id);
        }
        workspace.predicate();
        return table.isLive(id) && options.filter().test(table.metadata(), id);
    }

    private static SearchResult filteredResult(
            List<Neighbor> found,
            SearchOptions options,
            QueryWorkspace workspace,
            String reason,
            int baseDistances) {
        if (options.filterMode() == FilterMode.TRAVERSAL) {
            return traversalResult(found, options.k(), workspace, reason, baseDistances);
        }
        found.sort(null);
        return new SearchResult(found.subList(0, Math.min(options.k(), found.size())),
                "hnsw_pre_filter", workspace.counters());
    }

    private static void admitEligibleCandidate(
            PrimitiveNeighborHeap frontier,
            PrimitiveNeighborHeap eligible,
            int next,
            float score,
            boolean matches,
            int efSearch,
            QueryWorkspace workspace) {
        // navigation admits every distance tie; eligible-heap eviction still breaks ties by ID.
        if (eligible.size() < efSearch || score <= eligible.firstDistance()) {
            frontier.add(next, score);
            workspace.queue();
            if (matches) {
                eligible.add(next, score);
                workspace.queue();
                if (eligible.size() > efSearch) {
                    eligible.removeFirst();
                    workspace.queue();
                }
            }
            workspace.observePrimitiveQueues(frontier, eligible);
        }
    }

    private static SearchResult traversalResult(
            List<Neighbor> found,
            int k,
            QueryWorkspace workspace,
            String reason,
            int baseDistances) {
        var ordered = new ArrayList<>(found);
        ordered.sort(null);
        List<Neighbor> topK = ordered.subList(0, Math.min(k, ordered.size()));
        var diagnostics = new TraversalDiagnostics(
                TRAVERSAL_POLICY, reason, reason.equals("work_limit"), baseDistances);
        return new SearchResult(topK, "hnsw_traversal", workspace.counters(), diagnostics);
    }

    public int degreeCapacity(int layer) {
        return layer == 0 ? 2 * parameters.m() : parameters.m();
    }

    public int entryPoint() {
        return entryPoint;
    }

    public int maxLevel() {
        return maxLevel;
    }

    public int size() {
        return size;
    }

    public int level(int id) {
        Objects.checkIndex(id, size);
        return levels[id];
    }

    public int[] neighbors(int id, int layer) {
        Objects.checkIndex(id, size);
        Objects.checkIndex(layer, levels[id] + 1);
        return Arrays.copyOf(links[id][layer], counts[id][layer]);
    }

    /** current topology, including explicit repairs. Save before maintenance for initial construction identity. */
    public String constructionChecksumSha256() {
        return topologyChecksumSha256();
    }

    /** same historical fingerprint format; independent of query backend, liveness and workspace history. */
    public String topologyChecksumSha256() {
        return topologyChecksumSha256(links, counts);
    }

    private String topologyChecksumSha256(int[][][] topology, int[][] degrees) {
        try {
            var digest = MessageDigest.getInstance("SHA-256");
            var buffer = ByteBuffer.allocate(CHECKSUM_BUFFER_CAPACITY_BYTES);
            IntConsumer integer = value -> {
                if (buffer.remaining() < Integer.BYTES) {
                    digest.update(buffer.array(), 0, buffer.position());
                    buffer.clear();
                }
                buffer.putInt(value);
            };
            integer.accept(1); // fingerprint format version; big-endian 32-bit words.
            integer.accept(table.storage().dimensions());
            integer.accept(parameters.m());
            integer.accept(parameters.efConstruction());
            integer.accept((int) (parameters.seed() >>> 32));
            integer.accept((int) parameters.seed());
            integer.accept(size);
            integer.accept(entryPoint);
            integer.accept(maxLevel);
            for (int id = 0; id < size; id++) {
                appendNodeTopology(integer, id, topology, degrees);
            }
            digest.update(buffer.array(), 0, buffer.position());
            return HexFormat.of().formatHex(digest.digest());
        } catch (NoSuchAlgorithmException exception) {
            throw new IllegalStateException(exception);
        }
    }

    private void appendNodeTopology(
            IntConsumer integer, int id, int[][][] topology, int[][] degrees) {
        integer.accept(levels[id]);
        for (int layer = 0; layer <= levels[id]; layer++) {
            integer.accept(degrees[id][layer]);
            for (int i = 0; i < degrees[id][layer]; i++) {
                integer.accept(topology[id][layer][i]);
            }
        }
    }

    public long primitivePayloadBytes() {
        long bytes = (long) Integer.BYTES * levels.length;
        for (int id = 0; id < size; id++) {
            bytes += (long) Integer.BYTES * counts[id].length;
            for (int[] layer : links[id]) {
                bytes += (long) Integer.BYTES * layer.length;
            }
        }
        return bytes;
    }

    public long estimatedFootprintBytes() {
        long bytes = primitivePayloadBytes()
                + FOOTPRINT_INDEX_OBJECT_OVERHEAD_BYTES
                + FOOTPRINT_OUTER_SLOT_OVERHEAD_BYTES * links.length;
        for (int id = 0; id < size; id++) {
            bytes += FOOTPRINT_NODE_ARRAY_OVERHEAD_BYTES
                    + FOOTPRINT_LAYER_ARRAY_OVERHEAD_BYTES * links[id].length;
        }
        return bytes;
    }

    public long buildWorkspaceEstimatedBytes() {
        return insertionWorkspace.estimatedBytes();
    }

    public long retainedBuildWorkspaceEstimatedBytes() {
        return insertionWorkspace.retainedEstimatedBytes();
    }
}
