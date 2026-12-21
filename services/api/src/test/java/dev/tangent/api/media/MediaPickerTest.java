package dev.tangent.api.media;

import static org.assertj.core.api.Assertions.assertThat;

import java.util.List;

import org.junit.jupiter.api.Test;

class MediaPickerTest {

	private static Attachment item(long id, long concept, String kind, double confidence) {
		return new Attachment(id, concept, "s", kind, "t" + id, null, "u", null, null, null, confidence);
	}

	private static List<Long> ids(MediaPicker.Picked p) {
		return p.media().stream().map(a -> a == null ? null : a.contentId()).toList();
	}

	@Test
	void takesTheMostConfidentItemPerStepWhenKindsAlreadyMix() {
		var picked = MediaPicker.pick(List.of(1L, 2L), List.of(item(10, 1, "video", 0.9), item(11, 1, "paper", 0.7),
				item(20, 2, "paper", 0.8)), 2);
		assertThat(ids(picked)).containsExactly(10L, 20L);
		assertThat(picked.kinds()).isEqualTo(2);
	}

	@Test
	void givesUpTheLeastConfidenceToMixKinds() {
		// Videos are best everywhere; swapping step 2 to its paper costs 0.1, step 1 to its object 0.3.
		var picked = MediaPicker.pick(List.of(1L, 2L, 3L), List.of(item(10, 1, "video", 0.9), item(11, 1, "object", 0.6),
				item(20, 2, "video", 0.8), item(21, 2, "paper", 0.7), item(30, 3, "video", 0.9)), 2);
		assertThat(ids(picked)).containsExactly(10L, 21L, 30L);
	}

	@Test
	void oneKindIsFineWhenThatIsAllThereIs() {
		var picked = MediaPicker.pick(List.of(1L, 2L, 3L), List.of(item(10, 1, "video", 0.9), item(30, 3, "video", 0.6)), 2);
		assertThat(ids(picked)).containsExactly(10L, null, 30L);
		assertThat(picked.kinds()).isEqualTo(1);
	}

	@Test
	void anItemOnTwoStepsIsShownOnceWhereItIsMoreAbout() {
		var picked = MediaPicker.pick(List.of(1L, 2L), List.of(item(10, 1, "video", 0.7), item(10, 2, "video", 0.9),
				item(11, 1, "video", 0.6), item(20, 2, "paper", 0.65)), 1);
		assertThat(ids(picked)).containsExactly(11L, 10L);
	}

	@Test
	void noCandidatesMeansNoMedia() {
		var picked = MediaPicker.pick(List.of(1L, 2L), List.of(), 2);
		assertThat(ids(picked)).containsExactly(null, null);
		assertThat(picked.kinds()).isZero();
	}
}
