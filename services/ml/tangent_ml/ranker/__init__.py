"""Learns which trails to put first on the start screen (task 3.6).

The API records every list it offers with each trail's features (feed_lists), and the app says how far
down people looked and what they opened (feed_view, feed_open). `train` fits LightGBM's LambdaMART to
that and compares it with the order people were shown. It can only be switched on if it wins.
"""
