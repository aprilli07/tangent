import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';

// Screens draw their own header so phone and web look the same; native swipe-back still works.
export default function RootLayout() {
  return (
    <>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: '#f8fafc' } }} />
    </>
  );
}
