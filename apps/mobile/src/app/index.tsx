import { router } from 'expo-router';
import { useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  StyleSheet,
  Text,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { generateTrail } from '../api';
import { MAX_CONTENT_WIDTH, shared } from '../layout';

export default function Home() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  const [seed, setSeed] = useState('Silk Road');
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function start() {
    if (!seed.trim() || loading) return;
    setLoading(true);
    setError(null);
    try {
      const trail = await generateTrail(seed.trim());
      router.push({ pathname: '/trail/[id]', params: { id: trail.id } });
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }

  return (
    <SafeAreaView style={shared.screen}>
      <View style={[shared.column, { width }]}>
        <Text style={shared.logo}>Tangent</Text>
        <View style={styles.row}>
          <TextInput
            style={styles.input}
            value={seed}
            onChangeText={setSeed}
            placeholder="Start from a topic…"
            onSubmitEditing={start}
            returnKeyType="go"
            autoFocus
          />
          <Pressable style={styles.go} onPress={start} disabled={loading}>
            <Text style={styles.goText}>Go</Text>
          </Pressable>
        </View>
        {loading && <ActivityIndicator style={{ marginTop: 40 }} />}
        {error && <Text style={shared.error}>{error}</Text>}
      </View>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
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
});
