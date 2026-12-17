/// CropNet AI — Farm & Maharashtra Spatial Models
///
/// Matches FastAPI schemas in `services/api/app/schemas/farm.py` and
/// `services/api/app/schemas/geospatial.py`.

class MaharashtraAgroClimaticZoneSpec {
  final String code;
  final String name;
  final String label;

  const MaharashtraAgroClimaticZoneSpec({
    required this.code,
    required this.name,
    required this.label,
  });
}

const List<MaharashtraAgroClimaticZoneSpec> kMaharashtraAgroClimaticZones = [
  MaharashtraAgroClimaticZoneSpec(
    code: 'VRL',
    name: 'Very High Rainfall with Lateritic Soils',
    label: 'VRL - Very High Rainfall with Lateritic Soils',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'VRN',
    name: 'Very High Rainfall with Non-Lateritic Soils',
    label: 'VRN - Very High Rainfall with Non-Lateritic Soils',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'GH',
    name: 'Ghat Zone',
    label: 'GH - Ghat Zone',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'TR1',
    name: 'Transition Zone I',
    label: 'TR1 - Transition Zone I',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'TR2',
    name: 'Transition Zone II',
    label: 'TR2 - Transition Zone II',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'SC',
    name: 'Scarcity Zone',
    label: 'SC - Scarcity Zone',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'AR',
    name: 'Assured Rainfall Zone',
    label: 'AR - Assured Rainfall Zone',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'MR',
    name: 'Moderate Rainfall Zone',
    label: 'MR - Moderate Rainfall Zone',
  ),
  MaharashtraAgroClimaticZoneSpec(
    code: 'HRM',
    name: 'High Rainfall with Mixed-Parent-Material Soils',
    label: 'HRM - High Rainfall with Mixed-Parent-Material Soils',
  ),
];

abstract class GeoJsonGeometry {
  String get type;
  List<dynamic> get coordinates;
  Map<String, dynamic> toJson();

  factory GeoJsonGeometry.fromJson(Map<String, dynamic> json) {
    final type = json['type'] as String? ?? 'Polygon';
    switch (type) {
      case 'Point':
        return GeoJsonPoint.fromJson(json);
      case 'MultiPolygon':
        return GeoJsonMultiPolygon.fromJson(json);
      case 'Polygon':
      default:
        return GeoJsonPolygon.fromJson(json);
    }
  }
}

class GeoJsonPoint implements GeoJsonGeometry {
  @override
  final String type;
  @override
  final List<double> coordinates; // [longitude, latitude]

  const GeoJsonPoint({
    this.type = 'Point',
    required this.coordinates,
  });

  double get longitude => coordinates[0];
  double get latitude => coordinates[1];

  factory GeoJsonPoint.fromJson(Map<String, dynamic> json) {
    final rawCoords = json['coordinates'] as List<dynamic>;
    final parsed = rawCoords.map<double>((c) => (c as num).toDouble()).toList();
    return GeoJsonPoint(
      type: json['type'] as String? ?? 'Point',
      coordinates: parsed,
    );
  }

  @override
  Map<String, dynamic> toJson() {
    return {
      'type': type,
      'coordinates': coordinates,
    };
  }
}

class GeoJsonPolygon implements GeoJsonGeometry {
  @override
  final String type;
  @override
  final List<List<List<double>>> coordinates;

  const GeoJsonPolygon({
    this.type = 'Polygon',
    required this.coordinates,
  });

  factory GeoJsonPolygon.fromJson(Map<String, dynamic> json) {
    final rawCoords = json['coordinates'] as List<dynamic>;
    final parsedCoords = rawCoords.map<List<List<double>>>((ring) {
      return (ring as List<dynamic>).map<List<double>>((pt) {
        return (pt as List<dynamic>).map<double>((c) => (c as num).toDouble()).toList();
      }).toList();
    }).toList();

    return GeoJsonPolygon(
      type: json['type'] as String? ?? 'Polygon',
      coordinates: parsedCoords,
    );
  }

  @override
  Map<String, dynamic> toJson() {
    return {
      'type': type,
      'coordinates': coordinates,
    };
  }
}

class GeoJsonMultiPolygon implements GeoJsonGeometry {
  @override
  final String type;
  @override
  final List<List<List<List<double>>>> coordinates;

  const GeoJsonMultiPolygon({
    this.type = 'MultiPolygon',
    required this.coordinates,
  });

  factory GeoJsonMultiPolygon.fromJson(Map<String, dynamic> json) {
    final rawCoords = json['coordinates'] as List<dynamic>;
    final parsedPolys = rawCoords.map<List<List<List<double>>>>((poly) {
      return (poly as List<dynamic>).map<List<List<double>>>((ring) {
        return (ring as List<dynamic>).map<List<double>>((pt) {
          return (pt as List<dynamic>).map<double>((c) => (c as num).toDouble()).toList();
        }).toList();
      }).toList();
    }).toList();

    return GeoJsonMultiPolygon(
      type: json['type'] as String? ?? 'MultiPolygon',
      coordinates: parsedPolys,
    );
  }

  @override
  Map<String, dynamic> toJson() {
    return {
      'type': type,
      'coordinates': coordinates,
    };
  }
}

class AgroClimaticZoneIntersection {
  final String zoneCode;
  final String zoneName;
  final String zoneLabel;
  final double areaHectares;
  final double areaAcres;
  final double? percentageOfFarmMappedArea;
  final String containmentStatus;
  final String sourceProvenance;
  final String datasetVersion;
  final String licence;

  const AgroClimaticZoneIntersection({
    required this.zoneCode,
    required this.zoneName,
    required this.zoneLabel,
    required this.areaHectares,
    required this.areaAcres,
    this.percentageOfFarmMappedArea,
    required this.containmentStatus,
    required this.sourceProvenance,
    required this.datasetVersion,
    required this.licence,
  });

  factory AgroClimaticZoneIntersection.fromJson(Map<String, dynamic> json) {
    return AgroClimaticZoneIntersection(
      zoneCode: json['zone_code'] as String,
      zoneName: json['zone_name'] as String,
      zoneLabel: json['zone_label'] as String,
      areaHectares: (json['area_hectares'] as num?)?.toDouble() ?? 0.0,
      areaAcres: (json['area_acres'] as num?)?.toDouble() ?? 0.0,
      percentageOfFarmMappedArea: (json['percentage_of_farm_mapped_area'] as num?)?.toDouble(),
      containmentStatus: json['containment_status'] as String? ?? 'unknown',
      sourceProvenance: json['source_provenance'] as String? ?? '',
      datasetVersion: json['dataset_version'] as String? ?? '',
      licence: json['licence'] as String? ?? '',
    );
  }
}

class FarmSpatialAnalysis {
  final String? farmId;
  final String geometryType;
  final int srid;
  final String areaProvenance;
  final String adminCoverageStatus;
  final String zoneCoverageStatus;
  final bool isMultiZone;
  final bool boundaryAmbiguous;
  final String overallZoneSummary;
  final List<AgroClimaticZoneIntersection> zoneIntersections;

  const FarmSpatialAnalysis({
    this.farmId,
    required this.geometryType,
    required this.srid,
    required this.areaProvenance,
    required this.adminCoverageStatus,
    required this.zoneCoverageStatus,
    required this.isMultiZone,
    required this.boundaryAmbiguous,
    required this.overallZoneSummary,
    required this.zoneIntersections,
  });

  factory FarmSpatialAnalysis.fromJson(Map<String, dynamic> json) {
    final admin = json['administrative_lookup'] as Map<String, dynamic>? ?? {};
    final acz = json['agro_climatic_zones'] as Map<String, dynamic>? ?? {};
    final rawIntersections = acz['intersections'] as List<dynamic>? ?? [];
    return FarmSpatialAnalysis(
      farmId: json['farm_id'] as String?,
      geometryType: json['geometry_type'] as String? ?? 'Polygon',
      srid: (json['srid'] as num?)?.toInt() ?? 4326,
      areaProvenance: json['area_provenance'] as String? ?? 'polygon_calculated',
      adminCoverageStatus: admin['coverage_status'] as String? ?? 'missing_verified_dataset',
      zoneCoverageStatus: acz['coverage_status'] as String? ?? 'missing_verified_dataset',
      isMultiZone: acz['is_multi_zone'] as bool? ?? false,
      boundaryAmbiguous: acz['boundary_ambiguous'] as bool? ?? false,
      overallZoneSummary: acz['overall_summary'] as String? ?? '',
      zoneIntersections: rawIntersections
          .map((item) => AgroClimaticZoneIntersection.fromJson(item as Map<String, dynamic>))
          .toList(),
    );
  }
}

class FarmCreate {
  final String name;
  final String? village;
  final String? taluka;
  final String? district;
  final String state;
  final String? irrigationType;
  final String? waterSource;
  final GeoJsonGeometry geometry;
  final double? declaredAreaHectares;
  final double? declaredAreaAcres;

  const FarmCreate({
    required this.name,
    this.village,
    this.taluka,
    this.district,
    this.state = 'Maharashtra',
    this.irrigationType = 'unknown',
    this.waterSource = 'unknown',
    required this.geometry,
    this.declaredAreaHectares,
    this.declaredAreaAcres,
  });

  Map<String, dynamic> toJson() {
    return {
      'name': name,
      if (village != null) 'village': village,
      if (taluka != null) 'taluka': taluka,
      if (district != null) 'district': district,
      'state': state,
      'irrigation_type': irrigationType,
      'water_source': waterSource,
      'geometry': geometry.toJson(),
      if (declaredAreaHectares != null) 'declared_area_hectares': declaredAreaHectares,
      if (declaredAreaAcres != null) 'declared_area_acres': declaredAreaAcres,
    };
  }
}

class FarmUpdate {
  final String? name;
  final String? village;
  final String? taluka;
  final String? district;
  final String? state;
  final String? irrigationType;
  final String? waterSource;
  final GeoJsonGeometry? geometry;
  final double? declaredAreaHectares;
  final double? declaredAreaAcres;

  const FarmUpdate({
    this.name,
    this.village,
    this.taluka,
    this.district,
    this.state,
    this.irrigationType,
    this.waterSource,
    this.geometry,
    this.declaredAreaHectares,
    this.declaredAreaAcres,
  });

  Map<String, dynamic> toJson() {
    final map = <String, dynamic>{};
    if (name != null) map['name'] = name;
    if (village != null) map['village'] = village;
    if (taluka != null) map['taluka'] = taluka;
    if (district != null) map['district'] = district;
    if (state != null) map['state'] = state;
    if (irrigationType != null) map['irrigation_type'] = irrigationType;
    if (waterSource != null) map['water_source'] = waterSource;
    if (geometry != null) map['geometry'] = geometry!.toJson();
    if (declaredAreaHectares != null) map['declared_area_hectares'] = declaredAreaHectares;
    if (declaredAreaAcres != null) map['declared_area_acres'] = declaredAreaAcres;
    return map;
  }
}

class Farm {
  final String id;
  final String ownerId;
  final String name;
  final String? village;
  final String? taluka;
  final String? district;
  final String state;
  final String? irrigationType;
  final String? waterSource;
  final String geometryType;
  final GeoJsonGeometry geometry;
  final double calculatedAreaHectares;
  final double calculatedAreaAcres;
  final double? declaredAreaHectares;
  final double? declaredAreaAcres;
  final double? effectiveAreaHectares;
  final double? effectiveAreaAcres;
  final String areaProvenance;
  final double centroidLatitude;
  final double centroidLongitude;
  final double latitude;
  final double longitude;
  final DateTime createdAt;
  final DateTime updatedAt;

  const Farm({
    required this.id,
    required this.ownerId,
    required this.name,
    this.village,
    this.taluka,
    this.district,
    required this.state,
    this.irrigationType,
    this.waterSource,
    this.geometryType = 'Polygon',
    required this.geometry,
    required this.calculatedAreaHectares,
    required this.calculatedAreaAcres,
    this.declaredAreaHectares,
    this.declaredAreaAcres,
    this.effectiveAreaHectares,
    this.effectiveAreaAcres,
    this.areaProvenance = 'polygon_calculated',
    required this.centroidLatitude,
    required this.centroidLongitude,
    required this.latitude,
    required this.longitude,
    required this.createdAt,
    required this.updatedAt,
  });

  factory Farm.fromJson(Map<String, dynamic> json) {
    final rawGeom = json['geometry'] as Map<String, dynamic>;
    final parsedGeom = GeoJsonGeometry.fromJson(rawGeom);
    return Farm(
      id: json['id'] as String,
      ownerId: json['owner_id'] as String,
      name: json['name'] as String,
      village: json['village'] as String?,
      taluka: json['taluka'] as String?,
      district: json['district'] as String?,
      state: json['state'] as String? ?? 'Maharashtra',
      irrigationType: json['irrigation_type'] as String?,
      waterSource: json['water_source'] as String?,
      geometryType: json['geometry_type'] as String? ?? parsedGeom.type,
      geometry: parsedGeom,
      calculatedAreaHectares: (json['calculated_area_hectares'] as num?)?.toDouble() ?? 0.0,
      calculatedAreaAcres: (json['calculated_area_acres'] as num?)?.toDouble() ?? 0.0,
      declaredAreaHectares: (json['declared_area_hectares'] as num?)?.toDouble(),
      declaredAreaAcres: (json['declared_area_acres'] as num?)?.toDouble(),
      effectiveAreaHectares: (json['effective_area_hectares'] as num?)?.toDouble(),
      effectiveAreaAcres: (json['effective_area_acres'] as num?)?.toDouble(),
      areaProvenance: json['area_provenance'] as String? ?? 'polygon_calculated',
      centroidLatitude: (json['centroid_latitude'] as num).toDouble(),
      centroidLongitude: (json['centroid_longitude'] as num).toDouble(),
      latitude: (json['latitude'] as num?)?.toDouble() ?? (json['centroid_latitude'] as num).toDouble(),
      longitude: (json['longitude'] as num?)?.toDouble() ?? (json['centroid_longitude'] as num).toDouble(),
      createdAt: DateTime.parse(json['created_at'] as String),
      updatedAt: DateTime.parse(json['updated_at'] as String),
    );
  }

  Map<String, dynamic> toJson() {
    return {
      'id': id,
      'owner_id': ownerId,
      'name': name,
      if (village != null) 'village': village,
      if (taluka != null) 'taluka': taluka,
      if (district != null) 'district': district,
      'state': state,
      if (irrigationType != null) 'irrigation_type': irrigationType,
      if (waterSource != null) 'water_source': waterSource,
      'geometry_type': geometryType,
      'geometry': geometry.toJson(),
      'calculated_area_hectares': calculatedAreaHectares,
      'calculated_area_acres': calculatedAreaAcres,
      if (declaredAreaHectares != null) 'declared_area_hectares': declaredAreaHectares,
      if (declaredAreaAcres != null) 'declared_area_acres': declaredAreaAcres,
      if (effectiveAreaHectares != null) 'effective_area_hectares': effectiveAreaHectares,
      if (effectiveAreaAcres != null) 'effective_area_acres': effectiveAreaAcres,
      'area_provenance': areaProvenance,
      'centroid_latitude': centroidLatitude,
      'centroid_longitude': centroidLongitude,
      'latitude': latitude,
      'longitude': longitude,
      'created_at': createdAt.toIso8601String(),
      'updated_at': updatedAt.toIso8601String(),
    };
  }
}
