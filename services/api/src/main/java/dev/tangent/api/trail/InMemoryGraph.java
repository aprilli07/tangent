package dev.tangent.api.trail;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.BitSet;
import java.util.Collection;
import java.util.HashMap;
import java.util.List;
import java.util.Map;

/**
 * An immutable snapshot of the trail graph and the scorer's features, held in primitive arrays so
 * a trail is computed without a database round trip.
 *
 * <p>Edges are stored in CSR (compressed sparse row) form: node {@code i}'s edges sit at
 * {@code [offsets[i], offsets[i + 1])} in {@code targets} and {@code weights}, strongest first.
 * Embeddings stay in their stored half-precision form ({@code short} per dimension) and are
 * widened on lookup, so scores match the Postgres path exactly while using half the memory.
 *
 * <p>Weights stay {@code double}, as Postgres returns them, for the same reason. For 193K concepts
 * and 3.4M edges: ~41 MB of edges, ~148 MB of embeddings. Postgres stays the
 * source of truth; a new snapshot replaces this one wholesale.
 */
public final class InMemoryGraph implements ConceptGraph, ConceptFeatures {

	private final long[] ids;
	private final int[] indexOf;
	private final int[] offsets;
	private final int[] targets;
	private final double[] weights;
	private final int dims;
	private final short[] vectors;
	private final BitSet hasVector;
	private final String[] categories;

	private InMemoryGraph(long[] ids, int[] indexOf, int[] offsets, int[] targets, double[] weights, int dims,
			short[] vectors, BitSet hasVector, String[] categories) {
		this.ids = ids;
		this.indexOf = indexOf;
		this.offsets = offsets;
		this.targets = targets;
		this.weights = weights;
		this.dims = dims;
		this.vectors = vectors;
		this.hasVector = hasVector;
		this.categories = categories;
	}

	public int nodeCount() {
		return ids.length;
	}

	public int edgeCount() {
		return targets.length;
	}

	/** Approximate heap used by the arrays, for logs and health. */
	public long approximateBytes() {
		return 8L * ids.length + 4L * indexOf.length + 4L * offsets.length + 4L * targets.length
				+ 8L * weights.length + 2L * vectors.length + hasVector.size() / 8 + 8L * categories.length;
	}

	private int index(long id) {
		return id >= 0 && id < indexOf.length ? indexOf[(int) id] : -1;
	}

	@Override
	public List<Edge> neighbors(long conceptId, int limit) {
		int i = index(conceptId);
		if (i < 0) {
			return List.of();
		}
		int from = offsets[i];
		int to = Math.min(offsets[i + 1], from + limit);
		List<Edge> out = new ArrayList<>(to - from);
		for (int e = from; e < to; e++) {
			out.add(new Edge(ids[targets[e]], weights[e]));
		}
		return out;
	}

	@Override
	public Map<Long, Features> features(Collection<Long> conceptIds) {
		Map<Long, Features> out = new HashMap<>(conceptIds.size() * 2);
		for (Long id : conceptIds) {
			int i = index(id);
			if (i < 0) {
				continue;
			}
			float[] v = null;
			if (hasVector.get(i)) {
				v = new float[dims];
				int base = i * dims;
				for (int d = 0; d < dims; d++) {
					v[d] = Float.float16ToFloat(vectors[base + d]);
				}
				VectorMath.normalizeInPlace(v);
			}
			out.put(id, new Features(v, categories[i]));
		}
		return out;
	}

	/**
	 * Collects nodes, then edges grouped by source in descending weight, and packs them. Edges
	 * whose source or target isn't a node are dropped: those are concepts trails never use.
	 */
	public static final class Builder {

		private final int dims;
		private final int maxNeighbors;
		private long[] ids = new long[1024];
		private short[] vectors;
		private final BitSet hasVector = new BitSet();
		private final List<String> categories = new ArrayList<>();
		private int nodes;

		private int[] indexOf;
		private int[] edgeCounts;
		private int[] sources = new int[1024];
		private int[] targets = new int[1024];
		private double[] weights = new double[1024];
		private int edges;
		private int lastSource = -1;
		private int dropped;

		public Builder(int dims, int maxNeighbors) {
			this.dims = dims;
			this.maxNeighbors = maxNeighbors;
			this.vectors = new short[1024 * dims];
		}

		/** @param vector half-precision embedding of length {@code dims}, or null */
		public Builder node(long id, short[] vector, String category) {
			if (indexOf != null) {
				throw new IllegalStateException("Add every node before the first edge");
			}
			if (nodes == ids.length) {
				ids = Arrays.copyOf(ids, nodes * 2);
				vectors = Arrays.copyOf(vectors, nodes * 2 * dims);
			}
			if (vector != null) {
				if (vector.length != dims) {
					throw new IllegalArgumentException("Expected " + dims + " dimensions, got " + vector.length);
				}
				System.arraycopy(vector, 0, vectors, nodes * dims, dims);
				hasVector.set(nodes);
			}
			ids[nodes++] = id;
			categories.add(category == null ? null : category.intern());
			return this;
		}

		/** Edges must arrive grouped by source, strongest first; past {@code maxNeighbors} they are ignored. */
		public Builder edge(long src, long dst, double weight) {
			if (indexOf == null) {
				indexNodes();
			}
			int s = src >= 0 && src < indexOf.length ? indexOf[(int) src] : -1;
			int d = dst >= 0 && dst < indexOf.length ? indexOf[(int) dst] : -1;
			if (s < 0 || d < 0) {
				dropped++;
				return this;
			}
			if (s != lastSource && edgeCounts[s] > 0) {
				throw new IllegalStateException("Edges of concept " + src + " are not contiguous");
			}
			lastSource = s;
			if (edgeCounts[s] >= maxNeighbors) {
				return this;
			}
			if (edges == targets.length) {
				sources = Arrays.copyOf(sources, edges * 2);
				targets = Arrays.copyOf(targets, edges * 2);
				weights = Arrays.copyOf(weights, edges * 2);
			}
			sources[edges] = s;
			targets[edges] = d;
			weights[edges] = weight;
			edges++;
			edgeCounts[s]++;
			return this;
		}

		private void indexNodes() {
			long max = 0;
			for (int i = 0; i < nodes; i++) {
				if (ids[i] < 0 || ids[i] > Integer.MAX_VALUE - 1) {
					throw new IllegalArgumentException("Concept id out of range: " + ids[i]);
				}
				max = Math.max(max, ids[i]);
			}
			indexOf = new int[(int) max + 1];
			Arrays.fill(indexOf, -1);
			for (int i = 0; i < nodes; i++) {
				if (indexOf[(int) ids[i]] >= 0) {
					throw new IllegalArgumentException("Duplicate concept id " + ids[i]);
				}
				indexOf[(int) ids[i]] = i;
			}
			edgeCounts = new int[nodes];
		}

		public int droppedEdges() {
			return dropped;
		}

		/**
		 * Edges arrive grouped by source but sources may come in any order, so they are placed into
		 * CSR order here with one counting pass. Within a source the arrival order (strongest first)
		 * is kept.
		 */
		public InMemoryGraph build() {
			if (indexOf == null) {
				indexNodes();
			}
			int[] offsets = new int[nodes + 1];
			for (int i = 0; i < nodes; i++) {
				offsets[i + 1] = offsets[i] + edgeCounts[i];
			}
			int[] csrTargets = new int[edges];
			double[] csrWeights = new double[edges];
			int[] cursor = Arrays.copyOf(offsets, nodes);
			for (int e = 0; e < edges; e++) { // stable: each source keeps its arrival (weight) order
				int at = cursor[sources[e]]++;
				csrTargets[at] = targets[e];
				csrWeights[at] = weights[e];
			}
			return new InMemoryGraph(Arrays.copyOf(ids, nodes), indexOf, offsets, csrTargets, csrWeights, dims,
					Arrays.copyOf(vectors, nodes * dims), (BitSet) hasVector.clone(),
					categories.toArray(String[]::new));
		}
	}
}
