import { Link, router } from 'expo-router';
import { useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Image, Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { ApiError, Concept, generateTrail, getInterests, getOnboardingCards, Interest, track } from '../api';
import { useAuth } from '../auth';
import { MAX_CONTENT_WIDTH, shared } from '../layout';
import { finishOnboarding, ready } from '../store';
import { SwipeCard } from '../SwipeCard';

const message = (e: unknown) => (e instanceof ApiError ? e.message : String(e));

// Pick interests, sort about 15 topics, then start a first trail from one that was new.
export default function Welcome() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const { status } = useAuth();
  const [interests, setInterests] = useState<Interest[] | null>(null);
  const [picked, setPicked] = useState<string[]>([]);
  const [cards, setCards] = useState<Concept[] | null>(null);
  const [answers, setAnswers] = useState<boolean[]>([]); // answers[i] is whether they know cards[i]
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const startedAt = useRef(0);

  const load = () =>
    getInterests().then(
      (all) => {
        setInterests(all);
        setError(null);
      },
      (e) => setError(message(e)),
    );
  useEffect(() => {
    startedAt.current = Date.now();
    load();
    ready.then(() => track('onboarding_start'));
  }, []);

  const toggle = (slug: string) =>
    setPicked((p) => (p.includes(slug) ? p.filter((s) => s !== slug) : [...p, slug]));

  async function run(action: () => Promise<void>) {
    setBusy(true);
    setError(null);
    try {
      await action();
    } catch (e) {
      setError(message(e));
    } finally {
      setBusy(false);
    }
  }

  const toCards = () =>
    run(async () => {
      const found = await getOnboardingCards(picked);
      if (!found.length) throw new ApiError('No topics for these yet. Try picking another one.', false);
      found.forEach((c) => c.thumbnailUrl && Image.prefetch(c.thumbnailUrl)?.catch(() => {}));
      setCards(found);
    });

  function answer(knows: boolean) {
    if (!cards) return;
    const next = [...answers, knows];
    setAnswers(next);
    if (next.length < cards.length) return;
    const known = cards.filter((_, i) => next[i]).map((c) => c.id);
    const unknown = cards.filter((_, i) => !next[i]).map((c) => c.id);
    finishOnboarding({ interests: picked, known, unknown });
    track('onboarding_complete', undefined, undefined, {
      seconds: Math.round((Date.now() - startedAt.current) / 1000),
      interests: picked.length,
      known: known.length,
      cards: cards.length,
    });
  }

  const startFrom = (title: string) =>
    run(async () => {
      const trail = await generateTrail(title);
      router.replace({ pathname: '/trail/[id]', params: { id: trail.id } });
    });

  const done = cards !== null && answers.length === cards.length;
  const current = cards && !done ? cards[answers.length] : null;
  // Something new to start from; if they knew everything, the hardest topic they were shown.
  const fresh = done ? cards.filter((_, i) => !answers[i]) : [];
  const starts = fresh.length ? fresh.slice(0, 4) : (cards ?? []).slice(2, 3);

  return (
    <SafeAreaView style={shared.screen}>
      <ScrollView style={{ width }} contentContainerStyle={styles.page} scrollEnabled={!current}>
        <Link href="/" asChild>
          <Pressable accessibilityRole="link">
            <Text style={[shared.logo, styles.logo]}>Tangent</Text>
          </Pressable>
        </Link>

        {!cards && (
          <>
            <Text style={styles.heading}>What are you into?</Text>
            <Text style={styles.muted}>Pick a few.</Text>
            {!interests && !error && <ActivityIndicator />}
            <View style={styles.chips}>
              {interests?.map((i) => {
                const on = picked.includes(i.slug);
                return (
                  <Pressable
                    key={i.slug}
                    accessibilityRole="checkbox"
                    accessibilityState={{ checked: on }}
                    aria-checked={on}
                    accessibilityLabel={i.name}
                    style={StyleSheet.flatten([styles.chip, on && styles.chipOn])}
                    onPress={() => toggle(i.slug)}
                  >
                    <Text style={[styles.chipText, on && styles.chipTextOn]}>
                      {`${i.emoji}\u2002${i.name}`}
                    </Text>
                  </Pressable>
                );
              })}
            </View>
            {interests && (
              <Pressable
                accessibilityRole="button"
                style={StyleSheet.flatten([styles.primary, (!picked.length || busy) && styles.off])}
                disabled={!picked.length || busy}
                onPress={toCards}
              >
                <Text style={styles.primaryText}>{busy ? 'Getting topics…' : 'Next'}</Text>
              </Pressable>
            )}
          </>
        )}

        {current && cards && (
          <>
            <Text style={styles.heading}>Could you explain this to a friend?</Text>
            <View style={styles.progress} accessibilityLabel={`Topic ${answers.length + 1} of ${cards.length}`}>
              {cards.map((c, i) => (
                <View key={c.id} style={[styles.segment, i <= answers.length && styles.segmentOn]} />
              ))}
            </View>
            <SwipeCard key={current.id} concept={current} width={width} onAnswer={answer} />
            {answers.length > 0 && (
              <Pressable accessibilityRole="button" style={styles.undo} onPress={() => setAnswers(answers.slice(0, -1))}>
                <Text style={styles.muted}>Undo last</Text>
              </Pressable>
            )}
          </>
        )}

        {done && (
          <>
            <Text style={styles.heading}>
              You know {answers.filter(Boolean).length} of {cards.length}
            </Text>
            <Text style={styles.muted}>{fresh.length ? 'Start with something new to you:' : 'All of them! Try going deeper:'}</Text>
            <View style={styles.chips}>
              {starts.map((c) => (
                <Pressable key={c.id} accessibilityRole="button" style={styles.chip} disabled={busy} onPress={() => startFrom(c.title)}>
                  <Text style={styles.chipText}>{c.title}</Text>
                </Pressable>
              ))}
            </View>
            {busy && <ActivityIndicator />}
            <View style={styles.row}>
              <Link href="/" asChild>
                <Pressable accessibilityRole="button" style={shared.pill}>
                  <Text style={shared.pillText}>Pick my own topic</Text>
                </Pressable>
              </Link>
              {status === 'out' && (
                <Link href="/account" asChild>
                  <Pressable accessibilityRole="button" style={shared.pill}>
                    <Text style={shared.pillText}>Sign in to keep this</Text>
                  </Pressable>
                </Link>
              )}
            </View>
          </>
        )}

        {error && (
          <View style={styles.row}>
            <Text style={styles.error}>{error}</Text>
            {!interests && (
              <Pressable accessibilityRole="button" style={shared.pill} onPress={load}>
                <Text style={shared.pillText}>Try again</Text>
              </Pressable>
            )}
          </View>
        )}
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  page: { paddingHorizontal: 16, paddingBottom: 24, gap: 14 },
  logo: { marginHorizontal: 0 },
  heading: { fontSize: 24, fontWeight: '800', color: '#111827' },
  muted: { color: '#6b7280', fontSize: 15 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 10 },
  chip: { backgroundColor: '#fff', borderWidth: 1, borderColor: '#e5e7eb', borderRadius: 999, paddingVertical: 10, paddingHorizontal: 16 },
  chipOn: { backgroundColor: '#4f46e5', borderColor: '#4f46e5' },
  chipText: { color: '#374151', fontSize: 15, fontWeight: '600' },
  chipTextOn: { color: '#fff' },
  primary: { backgroundColor: '#4f46e5', borderRadius: 14, paddingVertical: 14, alignItems: 'center', marginTop: 6 },
  primaryText: { color: '#fff', fontWeight: '700', fontSize: 16 },
  off: { opacity: 0.4 },
  progress: { flexDirection: 'row', gap: 4 },
  segment: { flex: 1, height: 4, borderRadius: 2, backgroundColor: '#e5e7eb' },
  segmentOn: { backgroundColor: '#6366f1' },
  undo: { alignSelf: 'center', padding: 8 },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: 10, alignItems: 'center' },
  error: { color: '#b91c1c' },
});
