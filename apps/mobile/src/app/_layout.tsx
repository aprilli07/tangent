import { Stack } from 'expo-router';
import { StatusBar } from 'expo-status-bar';
import { useEffect } from 'react';

import { syncAccount } from '../api';
import { useAuth } from '../auth';
import { useStore } from '../store';

// Screens draw their own header so phone and web look the same; native swipe-back still works.
export default function RootLayout() {
  const userId = useAuth().account?.id;
  const { onboarding } = useStore();
  const unsent = onboarding && !onboarding.account ? onboarding : null; // new answers are sent at once
  useEffect(() => {
    if (userId) syncAccount();
  }, [userId, unsent]);
  return (
    <>
      <StatusBar style="dark" />
      <Stack screenOptions={{ headerShown: false, contentStyle: { backgroundColor: '#f8fafc' } }} />
    </>
  );
}
