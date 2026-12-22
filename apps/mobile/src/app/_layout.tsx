import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';

import { registerAccount } from '../api';
import { useAuth } from '../auth';

// Screens draw their own header so phone and web look the same; native swipe-back still works.
export default function RootLayout() {
  const userId = useAuth().account?.id;
  useEffect(() => {
    if (userId) registerAccount();
  }, [userId]);
  return (
    <>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: '#f8fafc' } }} />
    </>
  );
}
