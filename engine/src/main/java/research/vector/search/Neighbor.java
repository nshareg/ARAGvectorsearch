package research.vector.search;

public record Neighbor(int id, float distance) implements Comparable<Neighbor> {
    public Neighbor {
        if (id < 0 || !Float.isFinite(distance) || distance < 0) {
            throw new IllegalArgumentException("Invalid neighbor");
        }
    }

    @Override
    public int compareTo(Neighbor other) {
        int order = Float.compare(distance, other.distance);
        return order == 0 ? Integer.compare(id, other.id) : order;
    }
}
