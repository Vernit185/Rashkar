import 'dart:async';
import 'package:geolocator/geolocator.dart';

enum LocationCaptureStatus {
  success,
  permissionDenied,
  permissionPermanentlyDenied,
  serviceDisabled,
  timeout,
  error,
}

class DeviceLocationResult {
  final LocationCaptureStatus status;
  final double latitude;
  final double longitude;
  final double? accuracyMeters;
  final String? error;
  final bool requiresManualFallback;

  const DeviceLocationResult({
    required this.status,
    required this.latitude,
    required this.longitude,
    this.accuracyMeters,
    this.error,
    this.requiresManualFallback = false,
  });

  bool get isSuccess => status == LocationCaptureStatus.success;
}

abstract class GeolocationAdapter {
  Future<bool> isLocationServiceEnabled();
  Future<LocationPermission> checkPermission();
  Future<LocationPermission> requestPermission();
  Future<Position> getCurrentPosition({required Duration timeLimit});
}

class GeolocatorPlatformAdapter implements GeolocationAdapter {
  @override
  Future<bool> isLocationServiceEnabled() => Geolocator.isLocationServiceEnabled();

  @override
  Future<LocationPermission> checkPermission() => Geolocator.checkPermission();

  @override
  Future<LocationPermission> requestPermission() => Geolocator.requestPermission();

  @override
  Future<Position> getCurrentPosition({required Duration timeLimit}) {
    return Geolocator.getCurrentPosition(
      locationSettings: LocationSettings(
        accuracy: LocationAccuracy.high,
        timeLimit: timeLimit,
      ),
    );
  }
}

class DeviceGeolocationService {
  DeviceGeolocationService({GeolocationAdapter? adapter})
      : _adapter = adapter ?? GeolocatorPlatformAdapter();

  static DeviceGeolocationService instance = DeviceGeolocationService();

  final GeolocationAdapter _adapter;

  Future<DeviceLocationResult> getCurrentPosition({
    Duration timeout = const Duration(seconds: 12),
  }) async {
    try {
      final serviceEnabled = await _adapter.isLocationServiceEnabled();
      if (!serviceEnabled) {
        return const DeviceLocationResult(
          status: LocationCaptureStatus.serviceDisabled,
          latitude: 0,
          longitude: 0,
          error: 'Location services (GPS) are disabled. Enable GPS or enter farm coordinates manually.',
          requiresManualFallback: true,
        );
      }

      var permission = await _adapter.checkPermission();
      if (permission == LocationPermission.denied) {
        permission = await _adapter.requestPermission();
        if (permission == LocationPermission.denied) {
          return const DeviceLocationResult(
            status: LocationCaptureStatus.permissionDenied,
            latitude: 0,
            longitude: 0,
            error: 'Location permission denied. Tap the map or enter coordinates manually.',
            requiresManualFallback: true,
          );
        }
      }

      if (permission == LocationPermission.deniedForever) {
        return const DeviceLocationResult(
          status: LocationCaptureStatus.permissionPermanentlyDenied,
          latitude: 0,
          longitude: 0,
          error:
              'Location permission is permanently denied. Enable location access in system settings or place your farm pin manually.',
          requiresManualFallback: true,
        );
      }

      final position = await _adapter.getCurrentPosition(timeLimit: timeout);
      return DeviceLocationResult(
        status: LocationCaptureStatus.success,
        latitude: position.latitude,
        longitude: position.longitude,
        accuracyMeters: position.accuracy,
        requiresManualFallback: false,
      );
    } on TimeoutException {
      return const DeviceLocationResult(
        status: LocationCaptureStatus.timeout,
        latitude: 0,
        longitude: 0,
        error: 'GPS request timed out. Move to open sky or enter farm coordinates manually.',
        requiresManualFallback: true,
      );
    } catch (e) {
      return DeviceLocationResult(
        status: LocationCaptureStatus.error,
        latitude: 0,
        longitude: 0,
        error: 'Unable to acquire device GPS ($e). Enter coordinates manually or pick on map.',
        requiresManualFallback: true,
      );
    }
  }
}
