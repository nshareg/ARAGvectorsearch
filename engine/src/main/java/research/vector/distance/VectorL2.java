package research.vector.distance;

import java.util.Objects;
import jdk.incubator.vector.FloatVector;
import jdk.incubator.vector.VectorSpecies;
import research.vector.storage.HeapFloatStorage;

/**
 * preferred-species float32 squared L2, without FMA, vector copies or scratch arrays per score.
 * full blocks accumulate independently in lanes, followed by an ascending-lane scalar reduction and a scalar tail.
 * explicit lane order avoids reduceLanes(ADD) reassociation across JIT tiers. Scores and near-tie
 * rankings may still differ from ScalarL2 because dimensions are accumulated in separate lanes.
 * prepared queries borrow the caller's array, which must remain unchanged throughout their use.
 */
public final class VectorL2 implements DistanceComputer {
    private static final VectorSpecies<Float> SPECIES = FloatVector.SPECIES_PREFERRED;
    public static final String SEMANTICS = "original_float32_vector_lane_accumulation_squared_l2";

    private final HeapFloatStorage storage;

    public VectorL2(HeapFloatStorage storage) {
        this.storage = Objects.requireNonNull(storage);
    }

    public static int preferredBitSize() {
        return SPECIES.vectorBitSize();
    }

    public static int preferredLaneCount() {
        return SPECIES.length();
    }

    @Override
    public QueryDistances prepare(float[] query) {
        storage.validate(query);
        return new QueryDistances() {
            @Override
            public float score(int id) {
                storage.checkId(id);
                int dimensions = storage.dimensions();
                return squared(query, 0, storage.values, id * dimensions, dimensions);
            }

            @Override
            public void scoreBatch(
                    int[] ids, int offset, int count, float[] output, int outputOffset) {
                storage.checkAccess();
                QueryDistances.super.scoreBatch(ids, offset, count, output, outputOffset);
            }

            @Override
            public float scoreVector(float[] vector) {
                storage.validate(vector);
                return squared(query, 0, vector, 0, storage.dimensions());
            }
        };
    }

    @Override
    public float between(int leftId, int rightId) {
        storage.checkId(leftId);
        storage.checkId(rightId);
        int dimensions = storage.dimensions();
        return squared(storage.values, leftId * dimensions, storage.values, rightId * dimensions, dimensions);
    }

    private static float squared(float[] left, int a, float[] right, int b, int dimensions) {
        int bound = SPECIES.loopBound(dimensions);
        var sum = FloatVector.zero(SPECIES);
        int d = 0;
        for (; d < bound; d += SPECIES.length()) {
            var delta = FloatVector.fromArray(SPECIES, left, a + d)
                    .sub(FloatVector.fromArray(SPECIES, right, b + d));
            sum = sum.add(delta.mul(delta));
        }
        float total = 0;
        for (int lane = 0; lane < SPECIES.length(); lane++) {
            total += sum.lane(lane);
        }
        for (; d < dimensions; d++) {
            float delta = left[a + d] - right[b + d];
            total += delta * delta;
        }
        if (!Float.isFinite(total)) {
            throw new ArithmeticException("Non-finite squared-L2 distance");
        }
        return total;
    }
}
