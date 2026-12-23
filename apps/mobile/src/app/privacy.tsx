import { Link } from 'expo-router';
import * as WebBrowser from 'expo-web-browser';
import { Pressable, ScrollView, StyleSheet, Text, useWindowDimensions, View } from 'react-native';
import { SafeAreaView } from 'react-native-safe-area-context';

import { MAX_CONTENT_WIDTH, shared } from '../layout';

// Keep in step with what the code does: api.ts and store.ts here, UserRepository.delete in services/api.
const SECTIONS: { title: string; text: string[] }[] = [
  {
    title: 'Without an account',
    text: [
      'Your browser or phone keeps a random device number, your saved cards and the cards you marked "Know it". Tangent has no ads and no tracking cookies.',
      'What you do in the app (which trails and cards you open, finish, save or skip, and when) is sent to Tangent under that random number, not your name. It is used to pick better trails.',
    ],
  },
  {
    title: 'With an account',
    text: [
      'Signing in with Google gives Tangent your name, email address and profile picture. They are kept by Supabase, the service that handles sign-in. Tangent itself stores only your name.',
      'Your interests, what you do in the app and what Tangent thinks you already know are stored with your account.',
    ],
  },
  {
    title: 'Who else is involved',
    text: [
      'Nothing about you is sold or used for ads. The AI that writes "why this connects" only gets the text of two Wikipedia articles, nothing about you.',
      'Pictures load straight from Wikipedia, YouTube and museums, so those sites see your internet address, as with any web page. Tangent itself uses it only to stop floods of requests, for about a minute.',
      'Tangent uses YouTube API Services to find videos. It has no access to your YouTube account. Watching a video opens YouTube, where Google\'s privacy policy applies.',
    ],
  },
  {
    title: 'Deleting it',
    text: [
      'Choose "Delete my account" on the account page. Your sign-in, interests, reading history and everything worked out from them are deleted right away, including what the same device sent before you signed in, unless someone else signed in on it too.',
      'Copies disappear from backups within about a week and from the event log within about a month. Until then, Tangent remembers the deleted random numbers so that nothing is restored by accident.',
    ],
  },
];

export default function PrivacyScreen() {
  const width = Math.min(useWindowDimensions().width, MAX_CONTENT_WIDTH);
  return (
    <SafeAreaView style={shared.screen}>
      <ScrollView style={{ width }}>
        <Link href="/" asChild>
          <Pressable accessibilityRole="link">
            <Text style={shared.logo}>Tangent</Text>
          </Pressable>
        </Link>
        <View style={styles.body}>
          <Text style={styles.title} accessibilityRole="header">
            Privacy
          </Text>
          <Text style={styles.text}>Tangent is a student&apos;s personal project. This is all it stores about you.</Text>
          {SECTIONS.map((s) => (
            <View key={s.title} style={styles.section}>
              <Text style={styles.heading} accessibilityRole="header">
                {s.title}
              </Text>
              {s.text.map((t) => (
                <Text key={t} style={styles.text}>
                  {t}
                </Text>
              ))}
            </View>
          ))}
          <Text style={styles.link} onPress={() => WebBrowser.openBrowserAsync('https://policies.google.com/privacy')}>
            Google Privacy Policy
          </Text>
          <Text style={styles.link} onPress={() => WebBrowser.openBrowserAsync('https://www.youtube.com/t/terms')}>
            YouTube Terms of Service
          </Text>
          <Text style={styles.muted}>Last changed on December 22, 2026</Text>
        </View>
      </ScrollView>
    </SafeAreaView>
  );
}

const styles = StyleSheet.create({
  body: { margin: 16, gap: 10, paddingBottom: 32 },
  title: { fontSize: 24, fontWeight: '800', color: '#111827' },
  section: { gap: 8, marginTop: 10 },
  heading: { fontSize: 17, fontWeight: '700', color: '#111827' },
  text: { fontSize: 15, lineHeight: 22, color: '#374151' },
  link: { fontSize: 14, color: '#3730a3', textDecorationLine: 'underline' },
  muted: { fontSize: 13, color: '#6b7280' },
});
