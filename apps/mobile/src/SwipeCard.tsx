import { useEffect, useMemo, useState } from 'react';
import { Animated, Image, PanResponder, Platform, Pressable, StyleSheet, Text, View } from 'react-native';

import type { Concept } from './api';

const FAR_ENOUGH = 90; // how far a card is dragged before letting go counts as an answer

// One topic to sort: drag right (know it) or left (new to me), tap a button, or press an arrow key.
// Mount it with the topic's id as key, so each card starts in the middle.
export function SwipeCard({ concept, width, onAnswer }: { concept: Concept; width: number; onAnswer: (knows: boolean) => void }) {
  const [x] = useState(() => new Animated.Value(0));

  function fling(knows: boolean) {
    // A second tap while it flies off stops the first animation, which then doesn't finish or count.
    Animated.timing(x, { toValue: knows ? width * 1.2 : -width * 1.2, duration: 180, useNativeDriver: false }).start(
      ({ finished }) => finished && onAnswer(knows),
    );
  }

  const pan = useMemo(
    () =>
      PanResponder.create({
        onMoveShouldSetPanResponder: (_, g) => Math.abs(g.dx) > 8 && Math.abs(g.dx) > Math.abs(g.dy),
        onPanResponderTerminationRequest: () => false,
        onPanResponderMove: (_, g) => x.setValue(g.dx),
        onPanResponderRelease: (_, g) => {
          if (Math.abs(g.dx) > FAR_ENOUGH) fling(g.dx > 0);
          else Animated.spring(x, { toValue: 0, useNativeDriver: false }).start();
        },
        onPanResponderTerminate: () => Animated.spring(x, { toValue: 0, useNativeDriver: false }).start(),
      }),
    // the card is keyed by topic, so nothing it closes over changes for its lifetime
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [],
  );

  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === 'ArrowRight') fling(true);
      if (e.key === 'ArrowLeft') fling(false);
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const rotate = x.interpolate({ inputRange: [-width, width], outputRange: ['-12deg', '12deg'] });
  const yes = x.interpolate({ inputRange: [0, FAR_ENOUGH], outputRange: [0, 1], extrapolate: 'clamp' });
  const no = x.interpolate({ inputRange: [-FAR_ENOUGH, 0], outputRange: [1, 0], extrapolate: 'clamp' });

  return (
    <View style={styles.wrap}>
      <Animated.View {...pan.panHandlers} style={[styles.card, { transform: [{ translateX: x }, { rotate }] }]}>
        {concept.thumbnailUrl ? <Image source={{ uri: concept.thumbnailUrl }} style={styles.image} resizeMode="cover" /> : null}
        <Text style={styles.title}>{concept.title}</Text>
        <Text style={styles.summary} numberOfLines={concept.thumbnailUrl ? 3 : 8}>
          {concept.summary}
        </Text>
        <Animated.Text style={[styles.stamp, styles.stampYes, { opacity: yes }]}>Know it</Animated.Text>
        <Animated.Text style={[styles.stamp, styles.stampNo, { opacity: no }]}>New to me</Animated.Text>
      </Animated.View>
      <View style={styles.buttons}>
        <Pressable accessibilityRole="button" style={StyleSheet.flatten([styles.button, styles.no])} onPress={() => fling(false)}>
          <Text style={[styles.buttonText, styles.noText]}>← New to me</Text>
        </Pressable>
        <Pressable accessibilityRole="button" style={StyleSheet.flatten([styles.button, styles.yes])} onPress={() => fling(true)}>
          <Text style={styles.buttonText}>Know it →</Text>
        </Pressable>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: 20 },
  card: {
    backgroundColor: '#fff',
    borderRadius: 20,
    padding: 20,
    gap: 10,
    height: 360,
    overflow: 'hidden',
    userSelect: 'none', // dragging with a mouse would select the text
  },
  image: { width: '100%', height: 190, borderRadius: 12, backgroundColor: '#f3f4f6', pointerEvents: 'none' },
  title: { fontSize: 24, fontWeight: '700', color: '#111827' },
  summary: { fontSize: 15, lineHeight: 21, color: '#6b7280' },
  stamp: {
    position: 'absolute',
    top: 24,
    borderRadius: 999,
    overflow: 'hidden',
    paddingVertical: 6,
    paddingHorizontal: 14,
    fontWeight: '700',
    color: '#fff',
  },
  stampYes: { left: 24, backgroundColor: '#4f46e5' },
  stampNo: { right: 24, backgroundColor: '#6b7280' },
  buttons: { flexDirection: 'row', gap: 12 },
  button: { flex: 1, borderRadius: 14, paddingVertical: 14, alignItems: 'center' },
  buttonText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  yes: { backgroundColor: '#4f46e5' },
  no: { backgroundColor: '#e5e7eb' },
  noText: { color: '#374151' },
});
