"""Phase 4 Authoritative Deterministic Crop Recommendation Engine."""

from cropnet.services.api.app.services.recommendations.engine import (
    ENGINE_VERSION,
    evaluate_crop_recommendations,
    get_recommendation_run,
    list_farm_recommendation_history,
    replay_recommendation_run,
)
from cropnet.services.api.app.services.recommendations.input_builder import (
    build_typed_analysis_input,
)

__all__ = [
    "ENGINE_VERSION",
    "build_typed_analysis_input",
    "evaluate_crop_recommendations",
    "get_recommendation_run",
    "list_farm_recommendation_history",
    "replay_recommendation_run",
]
