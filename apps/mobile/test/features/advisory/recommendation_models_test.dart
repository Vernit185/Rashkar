import 'package:flutter_test/flutter_test.dart';
import 'package:cropnet_mobile/core/network/api_constants.dart';
import 'package:cropnet_mobile/features/advisory/models/advisory_models.dart';

void main() {
  test('Phase 4 ApiConstants endpoints match FastAPI recommendations router', () {
    expect(ApiConstants.recommendationsEvaluate, '/api/v1/recommendations/evaluate');
    expect(
      ApiConstants.recommendationsEvaluateFarm('farm-42'),
      '/api/v1/recommendations/farms/farm-42/evaluate',
    );
    expect(
      ApiConstants.recommendationRun('rec_001'),
      '/api/v1/recommendations/runs/rec_001',
    );
    expect(
      ApiConstants.recommendationFarmHistory('farm-42'),
      '/api/v1/recommendations/farms/farm-42/history',
    );
  });

  test('RecommendationRunResponse parses ranked, excluded, and insufficient-evidence sections', () {
    final json = {
      'run_id': 'rec_test_1',
      'farm_id': 'farm-42',
      'engine_version': 'cropnet-deterministic-v4.0.0',
      'knowledge_snapshot_version': 'v1',
      'analysis_date': '2026-10-20',
      'season_context': {
        'effective_season': 'rabi',
        'derivation_status': 'manual_selected',
      },
      'ranked_recommendations': [
        {
          'canonical_crop_code': 'chickpea',
          'english_name': 'Chickpea',
          'scientific_name': 'Cicer arietinum',
          'category': 'Pulses',
          'cycle_type': 'annual_seasonal',
          'rank': 1,
          'suitability_state': 'suitable',
          'evidence_confidence': {
            'level': 'high',
            'explanation': 'Tier 1 verified',
          },
          'criteria': [
            {
              'criterion_key': 'soil',
              'sub_parameter': 'soil_ph',
              'status': 'optimal',
              'observed_value': 7.0,
              'observed_unit': 'pH',
              'observed_origin': 'laboratory_measured',
              'explanation': 'Optimal soil pH',
            }
          ],
          'explanation': 'Suitable for Rabi.',
        }
      ],
      'hard_excluded_candidates': [],
      'insufficient_evidence_candidates': [
        {
          'canonical_crop_code': 'rice',
          'english_name': 'Rice',
          'scientific_name': 'Oryza sativa',
          'category': 'Cereals & Millets',
          'cycle_type': 'annual_seasonal',
          'suitability_state': 'insufficient_evidence',
          'evidence_confidence': {
            'level': 'insufficient',
            'explanation': 'Missing approved facts',
          },
          'explanation': 'Withheld',
        }
      ],
      'required_farmer_inputs': [
        {
          'field_key': 'previous_crop',
          'label': 'Previous Crop Grown on Plot',
          'field_type': 'string',
          'reason': 'Rotation check',
          'affected_crops': ['chickpea'],
        }
      ],
    };

    final parsed = RecommendationRunResponse.fromJson(json);
    expect(parsed.runId, 'rec_test_1');
    expect(parsed.effectiveSeason, 'rabi');
    expect(parsed.rankedRecommendations.length, 1);
    expect(parsed.rankedRecommendations.first.canonicalCropCode, 'chickpea');
    expect(parsed.rankedRecommendations.first.confidenceLevel, 'high');
    expect(parsed.insufficientEvidenceCandidates.length, 1);
    expect(parsed.insufficientEvidenceCandidates.first.suitabilityState, 'insufficient_evidence');
    expect(parsed.requiredFarmerInputs.first.fieldKey, 'previous_crop');
  });
}
