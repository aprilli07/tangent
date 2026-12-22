import { Link, router, useFocusEffect } from 'expo-router';
import { useCallback, useEffect, useState } from 'react';
import * as WebBrowser from 'expo-web-browser';
import {
  ActivityIndicator,
  Image,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { ApiError, Concept, Feed, generateTrail, getFeed, searchTopics, track } from '../api';
import { useAuth } from '../auth';
import { MAX_CONTENT_WIDTH, shared } from '../layout';
import { dismissWelcome, needsWelcome, useStore } from '../store';

// Shown while the box is empty and there are no ready-made trails to show instead.
const EXAMPLES = ['Octopus', 'Silk Road', 'Black hole', 'Jazz', 'Leonardo da Vinci', 'Coffee', 'Vikings', 'Origami'];

// Suggestions start at three letters: shorter prefixes match too much to be useful.
const MIN_QUERY = 3;

function useSuggestions(query: string): Concept[] {
  const [found, setFound] = useState<{ q: string; topics: Concept[] }>({ q: '', topics: [] });
  const q = query.trim();
  useEffect(() => {
    if (q.length < MIN_QUERY) return;
    const abort = new AbortController();
    const timer = setTimeout(() => {
      searchTopics(q, abort.signal).then((topics) => {
        if (!abort.signal.aborted) setFound({ q, topics });
      });
    }, 200); // wait for a pause in typing
    return () => {
      clearTimeout(timer);
      abort.abort();
    };
  }, [q]);
  return q.length >= MIN_QUERY && found.q === q ? found.topics : [];
}

// Asked for again on every visit: what was just read changes it. Null while the first one loads.
function useFeed(reader: string | null, ready: boolean): Feed | null {
  const [feed, setFeed] = useState<{ reader: string | null; value: Feed } | null>(null);
  useFocusEffect(
    useCallback(() => {
      if (!ready) return;
      let current = true;
      getFeed().then((value) => {
        if (current && value) setFeed({ reader, value });
      });
      return () => {
        current = false;
      };
    }, [reader, ready]),
  );
  return feed && feed.reader === reader ? feed.value : null;
}

export default function Home() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const store = useStore();
  const { saved } = store;
  const { status, account } = useAuth();
  const welcome = status !== 'loading' && needsWelcome(store, account?.id ?? null);
  const [query, setQuery] = useState('');
  const [picked, setPicked] = useState<string | null>(null);
  const [loading, setLoading] = useState<string | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const feed = useFeed(account?.id ?? null, status !== 'loading');
  const suggestions = useSuggestions(picked === query ? '' : query);

  async function start(title: string) {
    if (!title.trim() || loading) return;
    setQuery(title);
    setPicked(title);
    setLoading(title);
    setError(null);
    try {
      const trail = await generateTrail(title.trim());
      router.push({ pathname: '/trail/[id]', params: { id: trail.id } });
    } catch (e) {
      setError(e instanceof ApiError ? e : new ApiError(String(e), true));
    } finally {
      setLoading(null);
    }
  }

  // Enter takes the top suggestion when there is one: it is the exact title, or the closest.
  const submit = () => start(suggestions[0]?.title ?? query);

  return (
    <SafeAreaView style={shared.screen}>
      <ScrollView style={{ width }} keyboardShouldPersistTaps="handled">
        <View style={styles.header}>
          <Text style={shared.logo}>Tangent</Text>
          <View style={styles.nav}>
            <Link href="/saves" asChild>
              <Pressable accessibilityRole="link" style={shared.pill}>
                <Text style={shared.pillText}>Saved{saved.length ? ` (${saved.length})` : ''}</Text>
              </Pressable>
            </Link>
            {(status === 'in' || status === 'out') && (
              <Link href="/account" asChild>
                <Pressable accessibilityRole="link" style={shared.pill}>
                  <Text style={shared.pillText} numberOfLines={1}>
                    {account ? account.name.split(/[ @]/)[0].slice(0, 14) : 'Sign in'}
                  </Text>
                </Pressable>
              </Link>
            )}
          </View>
        </View>
        <Text style={styles.tagline}>Pick a topic. Follow where curious people went next.</Text>
        {welcome && (
          <View style={styles.welcome}>
            <Text style={styles.welcomeTitle}>New here?</Text>
            <Text style={styles.welcomeText}>
              Pick what you&apos;re into and sort 15 topics by whether you know them. It takes about a minute.
            </Text>
            <View style={styles.nav}>
              <Pressable accessibilityRole="button" style={styles.welcomeGo} onPress={() => router.push('/welcome')}>
                <Text style={styles.goText}>Let&apos;s go</Text>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                style={shared.pill}
                onPress={() => {
                  track('onboarding_skip');
                  dismissWelcome();
                }}
              >
                <Text style={shared.pillText}>Not now</Text>
              </Pressable>
            </View>
          </View>
        )}
        <View style={styles.row}>
          <TextInput
            style={styles.input}
            value={query}
            onChangeText={(t) => {
              setQuery(t);
              setError(null);
            }}
            placeholder="Start from a topic…"
            onSubmitEditing={submit}
            returnKeyType="go"
            autoCorrect={false}
            autoFocus={!welcome}
          />
          <Pressable accessibilityRole="button" style={styles.go} onPress={submit} disabled={!!loading} accessibilityLabel="Start trail">
            <Text style={styles.goText}>Go</Text>
          </Pressable>
        </View>

        {loading && (
          <View style={styles.loading}>
            <ActivityIndicator />
            <Text style={styles.muted}>Finding a trail from {loading}…</Text>
          </View>
        )}
        {error && !loading && (
          <View style={styles.errorBox}>
            <Text style={shared.error}>{error.message}</Text>
            {error.retry && (
              <Pressable accessibilityRole="button" style={StyleSheet.flatten([shared.pill, styles.retry])} onPress={submit}>
                <Text style={shared.pillText}>Try again</Text>
              </Pressable>
            )}
          </View>
        )}

        {!loading && suggestions.length > 0 && (
          <View style={styles.suggestions}>
            {suggestions.map((c) => (
              <Pressable accessibilityRole="button"
                key={c.id}
                style={({ pressed }) => [styles.suggestion, pressed && styles.pressed]}
                onPress={() => start(c.title)}
              >
                {c.thumbnailUrl ? (
                  <Image source={{ uri: c.thumbnailUrl }} style={styles.thumb} />
                ) : (
                  <View style={[styles.thumb, styles.thumbEmpty]} />
                )}
                <View style={{ flex: 1 }}>
                  <Text style={styles.suggestionTitle}>{c.title}</Text>
                  {c.summary ? (
                    <Text style={styles.muted} numberOfLines={1}>
                      {c.summary}
                    </Text>
                  ) : null}
                </View>
              </Pressable>
            ))}
          </View>
        )}

        {!loading && !query.trim() && !!feed?.trails.length && (
          <View style={styles.examples}>
            <Text style={styles.feedTitle}>{feed.personal ? 'For you' : "Today's trails"}</Text>
            {feed.trails.map((t) => (
              <Pressable
                accessibilityRole="button"
                key={t.trailId}
                style={({ pressed }) => [styles.feedCard, pressed && styles.pressed]}
                onPress={() => router.push({ pathname: '/trail/[id]', params: { id: t.trailId } })}
              >
                {t.thumbnailUrl ? (
                  <Image source={{ uri: t.thumbnailUrl }} style={styles.feedImage} />
                ) : (
                  <View style={[styles.feedImage, styles.thumbEmpty]} />
                )}
                <View style={styles.feedText}>
                  <Text style={styles.feedReason} numberOfLines={1}>
                    {t.reason}
                  </Text>
                  <Text style={styles.suggestionTitle} numberOfLines={1}>
                    {t.title}
                  </Text>
                  <Text style={styles.muted} numberOfLines={2}>
                    → {t.stops.join(' → ')}
                  </Text>
                </View>
              </Pressable>
            ))}
          </View>
        )}

        {!loading && !query.trim() && !feed?.trails.length && (
          <View style={styles.examples}>
            <Text style={styles.muted}>Or try one of these</Text>
            <View style={styles.chips}>
              {EXAMPLES.map((t) => (
                <Pressable accessibilityRole="button" key={t} style={shared.pill} onPress={() => start(t)}>
                  <Text style={shared.pillText}>{t}</Text>
                </Pressable>
              ))}
            </View>
          </View>
        )}

        {/* YouTube's API terms ask apps that show its videos to link its terms and Google's privacy policy. */}
        <Text style={styles.legal}>
          Topics from Wikipedia. Videos from YouTube:{' '}
          <Text style={styles.link} onPress={() => WebBrowser.openBrowserAsync('https://www.youtube.com/t/terms')}>
            YouTube Terms of Service
          </Text>
          {' · '}
          <Text style={styles.link} onPress={() => WebBrowser.openBrowserAsync('https://policies.google.com/privacy')}>
            Google Privacy Policy
          </Text>
        </Text>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', marginRight: 16 },
  nav: { flexDirection: 'row', gap: 8 },
  welcome: { backgroundColor: '#fff', borderRadius: 16, margin: 16, marginBottom: 0, padding: 16, gap: 10 },
  welcomeTitle: { fontSize: 18, fontWeight: '700', color: '#111827' },
  welcomeText: { color: '#374151', fontSize: 15, lineHeight: 21 },
  welcomeGo: { backgroundColor: '#4f46e5', borderRadius: 999, paddingVertical: 8, paddingHorizontal: 18 },
  tagline: { color: '#6b7280', marginHorizontal: 16, marginTop: 6 },
  row: { flexDirection: 'row', gap: 8, margin: 16 },
  input: {
    flex: 1,
    backgroundColor: '#fff',
    borderRadius: 12,
    paddingHorizontal: 14,
    paddingVertical: 10,
    fontSize: 16,
    borderWidth: 1,
    borderColor: '#e5e7eb',
  },
  go: { backgroundColor: '#4f46e5', borderRadius: 12, paddingHorizontal: 18, justifyContent: 'center' },
  goText: { color: '#fff', fontWeight: '700' },
  loading: { alignItems: 'center', gap: 8, marginTop: 32 },
  errorBox: { gap: 8 },
  retry: { alignSelf: 'flex-start', marginHorizontal: 16 },
  suggestions: {
    marginHorizontal: 16,
    backgroundColor: '#fff',
    borderRadius: 12,
    borderWidth: 1,
    borderColor: '#e5e7eb',
    overflow: 'hidden',
  },
  suggestion: { flexDirection: 'row', alignItems: 'center', gap: 12, padding: 10 },
  pressed: { backgroundColor: '#eef2ff' },
  thumb: { width: 40, height: 40, borderRadius: 8, backgroundColor: '#f3f4f6' },
  thumbEmpty: { borderWidth: 1, borderColor: '#e5e7eb' },
  suggestionTitle: { fontSize: 16, fontWeight: '600', color: '#111827' },
  muted: { color: '#6b7280', fontSize: 13 },
  examples: { marginHorizontal: 16, marginTop: 8, gap: 10 },
  feedTitle: { fontSize: 18, fontWeight: '700', color: '#111827' },
  feedCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: 12,
    padding: 12,
    backgroundColor: '#fff',
    borderRadius: 16,
    borderWidth: 1,
    borderColor: '#e5e7eb',
  },
  feedImage: { width: 72, height: 72, borderRadius: 12, backgroundColor: '#f3f4f6' },
  feedText: { flex: 1, gap: 2 },
  feedReason: { color: '#4f46e5', fontSize: 12, fontWeight: '600' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  legal: { color: '#9ca3af', fontSize: 11, marginHorizontal: 16, marginTop: 32, marginBottom: 16 },
  link: { textDecorationLine: 'underline' },
});
