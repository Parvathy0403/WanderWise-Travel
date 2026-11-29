"""Singleton loader for WanderWise trained scikit-learn ML models."""

import json
import os
import sys

from config.settings import Config

if Config.ML_DIR not in sys.path:
    sys.path.insert(0, Config.ML_DIR)

from budget_prediction import BudgetPredictor
from crowd_estimation import CrowdEstimator
from recommendation import DestinationRecommender
from seasonsmart import SeasonSmartPredictor
from sentiment_analysis import SentimentAnalyzer


class MLRegistry:
    _instance = None

    def __init__(self):
        self.recommender = DestinationRecommender()
        self.seasonsmart = SeasonSmartPredictor()
        self.budget = BudgetPredictor()
        self.crowd = CrowdEstimator()
        self.sentiment = SentimentAnalyzer()
        metrics_path = os.path.join(Config.ML_DIR, "evaluation", "metrics_report.json")
        self.metrics_report = {}
        if os.path.exists(metrics_path):
            with open(metrics_path, "r", encoding="utf-8") as f:
                self.metrics_report = json.load(f)

    @classmethod
    def get(cls):
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance
