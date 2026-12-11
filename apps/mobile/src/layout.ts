import { StyleSheet } from 'react-native';

// Cards stay phone-sized on laptops instead of stretching across the screen.
export const MAX_CONTENT_WIDTH = 640;

export const shared = StyleSheet.create({
  screen: { flex: 1, backgroundColor: '#f8fafc', paddingTop: 24, alignItems: 'center' },
  column: { flex: 1 },
  logo: { fontSize: 22, fontWeight: '800', marginHorizontal: 16, color: '#3730a3' },
  error: { color: '#b91c1c', marginHorizontal: 16, marginTop: 16 },
  pill: { paddingVertical: 8, paddingHorizontal: 14, borderRadius: 999, backgroundColor: '#eef2ff' },
  pillText: { color: '#3730a3', fontWeight: '600' },
});
