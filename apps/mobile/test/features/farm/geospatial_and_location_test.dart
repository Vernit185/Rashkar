import 'dart:async';
import 'package:flutter_test/flutter_test.dart';
import 'package:geolocator/geolocator.dart';

import 'package:cropnet_mobile/core/utils/device_geolocation_service.dart';
import 'package:cropnet_mobile/features/farm/models/farm_models.dart';

class MockGeolocationAdapter implements GeolocationAdapter {
  bool serviceEnabled;
  LocationPermission initialPermission;
  LocationPermission requestedPermission;
  Position? position;
  Object? error;

  MockGeolocationAdapter({
    this.serviceEnabled = true,
    this.initialPermission = LocationPermission.whileInUse,
    this.requestedPermission = LocationPermission.whileInUse,
    this.position,
    this.error,
  });

  @override
  Future<bool> isLocationServiceEnabled() async => serviceEnabled;

  @override
  Future<LocationPermission> checkPermission() async => initialPermission;

  @override
  Future<LocationPermission> requestPermission() async => requestedPermission;

  @override
  Future<Position> getCurrentPosition({required Duration timeLimit}) async {
    if (error != null) throw error!;
    return position!;
  }
}

void main() {
  group('DeviceGeolocationService & Maharashtra Spatial Models', () {
    test('Captures real device position when GPS and permissions are granted', () async {
      final adapter = MockGeolocationAdapter(
        serviceEnabled: true,
        initialPermission: LocationPermission.whileInUse,
        position: Position(
          longitude: 73.7898,
          latitude: 19.9975,
          timestamp: DateTime.utc(2026, 12, 17),
          accuracy: 8.5,
          altitude: 0,
          altitudeAccuracy: 0,
          heading: 0,
          headingAccuracy: 0,
          speed: 0,
          speedAccuracy: 0,
        ),
      );
      final svc = DeviceGeolocationService(adapter: adapter);
      final result = await svc.getCurrentPosition();

      expect(result.isSuccess, isTrue);
      expect(result.status, LocationCaptureStatus.success);
      expect(result.latitude, closeTo(19.9975, 1e-6));
      expect(result.longitude, closeTo(73.7898, 1e-6));
      expect(result.accuracyMeters, 8.5);
      expect(result.requiresManualFallback, isFalse);
    });

    test('Returns permissionDenied with manual fallback when user declines permission prompt', () async {
      final svc = DeviceGeolocationService(
        adapter: MockGeolocationAdapter(
          initialPermission: LocationPermission.denied,
          requestedPermission: LocationPermission.denied,
        ),
      );
      final result = await svc.getCurrentPosition();

      expect(result.isSuccess, isFalse);
      expect(result.status, LocationCaptureStatus.permissionDenied);
      expect(result.requiresManualFallback, isTrue);
      expect(result.error, contains('manually'));
    });

    test('Returns permissionPermanentlyDenied with manual fallback when deniedForever', () async {
      final svc = DeviceGeolocationService(
        adapter: MockGeolocationAdapter(
          initialPermission: LocationPermission.deniedForever,
        ),
      );
      final result = await svc.getCurrentPosition();

      expect(result.isSuccess, isFalse);
      expect(result.status, LocationCaptureStatus.permissionPermanentlyDenied);
      expect(result.requiresManualFallback, isTrue);
    });

    test('Returns serviceDisabled when device location service is turned off', () async {
      final svc = DeviceGeolocationService(
        adapter: MockGeolocationAdapter(serviceEnabled: false),
      );
      final result = await svc.getCurrentPosition();

      expect(result.isSuccess, isFalse);
      expect(result.status, LocationCaptureStatus.serviceDisabled);
      expect(result.requiresManualFallback, isTrue);
    });

    test('Returns timeout status and requiresManualFallback on GPS TimeoutException', () async {
      final svc = DeviceGeolocationService(
        adapter: MockGeolocationAdapter(error: TimeoutException('GPS timeout')),
      );
      final result = await svc.getCurrentPosition();

      expect(result.isSuccess, isFalse);
      expect(result.status, LocationCaptureStatus.timeout);
      expect(result.requiresManualFallback, isTrue);
    });

    test('Canonical 9 Maharashtra agro-climatic zone identifiers match spec', () {
      final codes = kMaharashtraAgroClimaticZones.map((z) => z.code).toList();
      expect(codes, ['VRL', 'VRN', 'GH', 'TR1', 'TR2', 'SC', 'AR', 'MR', 'HRM']);
    });

    test('Serializes Point-only FarmCreate with [lon, lat] order and declared area', () {
      const pointCreate = FarmCreate(
        name: 'Nagpur Citrus Plot',
        district: 'Nagpur',
        taluka: 'Katol',
        geometry: GeoJsonPoint(coordinates: [78.587, 21.268]),
        declaredAreaAcres: 4.5,
      );

      final payload = pointCreate.toJson();
      expect(payload['geometry']['type'], 'Point');
      expect(payload['geometry']['coordinates'], [78.587, 21.268]);
      expect(payload['declared_area_acres'], 4.5);
      expect(payload['district'], 'Nagpur');
    });

    test('Deserializes FarmSpatialAnalysis multi-zone intersections cleanly', () {
      final analysis = FarmSpatialAnalysis.fromJson({
        'farm_id': 'farm-123',
        'geometry_type': 'MultiPolygon',
        'srid': 4326,
        'area_provenance': 'polygon_calculated',
        'administrative_lookup': {'coverage_status': 'missing_verified_dataset'},
        'agro_climatic_zones': {
          'coverage_status': 'multi_zone_verified',
          'is_multi_zone': true,
          'boundary_ambiguous': true,
          'overall_summary': 'Spans TR2 and SC',
          'intersections': [
            {
              'zone_code': 'TR2',
              'zone_name': 'Transition Zone II',
              'zone_label': 'TR2 - Transition Zone II',
              'area_hectares': 3.0,
              'area_acres': 7.41,
              'percentage_of_farm_mapped_area': 60.0,
              'containment_status': 'multi_zone_intersection',
              'source_provenance': 'MPKV',
              'dataset_version': '1.0',
              'licence': 'CC-BY-4.0',
            },
            {
              'zone_code': 'SC',
              'zone_name': 'Scarcity Zone',
              'zone_label': 'SC - Scarcity Zone',
              'area_hectares': 2.0,
              'area_acres': 4.94,
              'percentage_of_farm_mapped_area': 40.0,
              'containment_status': 'multi_zone_intersection',
              'source_provenance': 'MPKV',
              'dataset_version': '1.0',
              'licence': 'CC-BY-4.0',
            },
          ],
        },
      });

      expect(analysis.geometryType, 'MultiPolygon');
      expect(analysis.isMultiZone, isTrue);
      expect(analysis.zoneIntersections.length, 2);
      expect(analysis.zoneIntersections[0].zoneCode, 'TR2');
      expect(analysis.zoneIntersections[1].percentageOfFarmMappedArea, 40.0);
    });
  });
}
