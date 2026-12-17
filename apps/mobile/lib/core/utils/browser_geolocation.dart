import 'device_geolocation_service.dart';

class BrowserLocationResult {
  final double latitude;
  final double longitude;
  final double? accuracy;
  final String? error;
  final LocationCaptureStatus status;
  final bool requiresManualFallback;

  const BrowserLocationResult({
    required this.latitude,
    required this.longitude,
    this.accuracy,
    this.error,
    this.status = LocationCaptureStatus.success,
    this.requiresManualFallback = false,
  });

  bool get isSuccess => status == LocationCaptureStatus.success && error == null;
}

Future<BrowserLocationResult> getLiveBrowserLocation({
  DeviceGeolocationService? service,
}) async {
  final svc = service ?? DeviceGeolocationService.instance;
  final result = await svc.getCurrentPosition();
  return BrowserLocationResult(
    latitude: result.latitude,
    longitude: result.longitude,
    accuracy: result.accuracyMeters,
    error: result.error,
    status: result.status,
    requiresManualFallback: result.requiresManualFallback,
  );
}
