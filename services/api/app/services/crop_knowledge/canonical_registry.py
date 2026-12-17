"""Authoritative immutable Maharashtra canonical crop registry and multilingual/legacy alias resolver.

This module is the single source of truth for canonical crop identities, categories,
annual/perennial cycle classifications, and explicit legacy/multilingual alias mappings
across CropNet backend services (Crop Knowledge Base, Heat Risk Engine, APY ingestion,
and Rashkar sub-modules).
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Tuple


@dataclass(frozen=True)
class CanonicalCropSpec:
    canonical_code: str
    english_name: str
    scientific_name: str
    marathi_name: str
    hindi_name: str
    category: str  # Cereals & Millets, Pulses, Oilseeds, Cash Crops, Vegetables, Fruits, Spices & Plantation
    cycle_type: str  # annual_seasonal | perennial_horticultural
    crop_catalog_id: Optional[str] = None
    legacy_ids: Tuple[str, ...] = ()
    aliases: Tuple[Tuple[str, str, str], ...] = ()  # (raw_name, language: en|mr|hi, script: latin|devanagari)


MAHARASHTRA_CANONICAL_CROPS: Tuple[CanonicalCropSpec, ...] = (
    # ── Cereals & Millets (6) ──
    CanonicalCropSpec(
        canonical_code="rice",
        english_name="Rice (Paddy)",
        scientific_name="Oryza sativa",
        marathi_name="भात",
        hindi_name="धान",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        legacy_ids=("paddy",),
        aliases=(
            ("Rice", "en", "latin"),
            ("Paddy", "en", "latin"),
            ("भात", "mr", "devanagari"),
            ("तांदूळ", "mr", "devanagari"),
            ("धान", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="wheat",
        english_name="Wheat",
        scientific_name="Triticum aestivum",
        marathi_name="गहू",
        hindi_name="गेहूं",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        crop_catalog_id="wheat",
        aliases=(
            ("Wheat", "en", "latin"),
            ("गहू", "mr", "devanagari"),
            ("गेहूं", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sorghum",
        english_name="Sorghum (Jowar)",
        scientific_name="Sorghum bicolor",
        marathi_name="ज्वारी",
        hindi_name="ज्वार",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        crop_catalog_id="sorghum",
        legacy_ids=("jowar",),
        aliases=(
            ("Sorghum", "en", "latin"),
            ("Jowar", "en", "latin"),
            ("Sorghum (Jowar)", "en", "latin"),
            ("Kharif Jowar", "en", "latin"),
            ("Rabi Jowar", "en", "latin"),
            ("ज्वारी", "mr", "devanagari"),
            ("ज्वार", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="bajra",
        english_name="Pearl Millet (Bajra)",
        scientific_name="Pennisetum glaucum",
        marathi_name="बाजरी",
        hindi_name="बाजरा",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        crop_catalog_id="bajra",
        legacy_ids=("pearl_millet",),
        aliases=(
            ("Bajra", "en", "latin"),
            ("Pearl Millet", "en", "latin"),
            ("Pearl Millet (Bajra)", "en", "latin"),
            ("बाजरी", "mr", "devanagari"),
            ("बाजरा", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="maize",
        english_name="Maize",
        scientific_name="Zea mays",
        marathi_name="मका",
        hindi_name="मक्का",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        crop_catalog_id="maize",
        legacy_ids=("corn",),
        aliases=(
            ("Maize", "en", "latin"),
            ("Corn", "en", "latin"),
            ("Maize (Corn)", "en", "latin"),
            ("मका", "mr", "devanagari"),
            ("मक्का", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="finger_millet",
        english_name="Finger Millet (Ragi / Nachani)",
        scientific_name="Eleusine coracana",
        marathi_name="नाचणी",
        hindi_name="रागी",
        category="Cereals & Millets",
        cycle_type="annual_seasonal",
        legacy_ids=("ragi", "nachani"),
        aliases=(
            ("Ragi", "en", "latin"),
            ("Finger Millet", "en", "latin"),
            ("Nachani", "mr", "latin"),
            ("नाचणी", "mr", "devanagari"),
            ("रागी", "hi", "devanagari"),
        ),
    ),
    # ── Pulses (8) ──
    CanonicalCropSpec(
        canonical_code="pigeon_pea",
        english_name="Pigeon Pea (Tur / Arhar)",
        scientific_name="Cajanus cajan",
        marathi_name="तूर",
        hindi_name="अरहर",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("tur", "arhar"),
        aliases=(
            ("Arhar/Tur", "en", "latin"),
            ("Arhar", "en", "latin"),
            ("Tur", "mr", "latin"),
            ("Pigeon Pea", "en", "latin"),
            ("Pigeonpea", "en", "latin"),
            ("तूर", "mr", "devanagari"),
            ("तुरी", "mr", "devanagari"),
            ("अरहर", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="chickpea",
        english_name="Chickpea (Gram / Harbhara)",
        scientific_name="Cicer arietinum",
        marathi_name="हरभरा",
        hindi_name="चना",
        category="Pulses",
        cycle_type="annual_seasonal",
        crop_catalog_id="chickpea",
        legacy_ids=("gram", "chana", "bengal_gram"),
        aliases=(
            ("Chickpea", "en", "latin"),
            ("Gram", "en", "latin"),
            ("Bengal Gram", "en", "latin"),
            ("Chana", "hi", "latin"),
            ("Harbhara", "mr", "latin"),
            ("हरभरा", "mr", "devanagari"),
            ("चना", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="green_gram",
        english_name="Green Gram (Moong)",
        scientific_name="Vigna radiata",
        marathi_name="मूग",
        hindi_name="मूंग",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("moong",),
        aliases=(
            ("Moong(Green Gram)", "en", "latin"),
            ("Moong", "en", "latin"),
            ("Green Gram", "en", "latin"),
            ("मूग", "mr", "devanagari"),
            ("मूंग", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="black_gram",
        english_name="Black Gram (Urad)",
        scientific_name="Vigna mungo",
        marathi_name="उडीद",
        hindi_name="उड़द",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("urad",),
        aliases=(
            ("Urad", "en", "latin"),
            ("Black Gram", "en", "latin"),
            ("Udid", "mr", "latin"),
            ("उडीद", "mr", "devanagari"),
            ("उड़द", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="moth_bean",
        english_name="Moth Bean (Matki)",
        scientific_name="Vigna aconitifolia",
        marathi_name="मटकी",
        hindi_name="मोठ",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("matki",),
        aliases=(
            ("Moth Bean", "en", "latin"),
            ("Matki", "mr", "latin"),
            ("मटकी", "mr", "devanagari"),
            ("मोठ", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="horse_gram",
        english_name="Horse Gram (Kulith)",
        scientific_name="Macrotyloma uniflorum",
        marathi_name="कुळीथ",
        hindi_name="कुलथी",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("kulith", "kulthi"),
        aliases=(
            ("Horse Gram", "en", "latin"),
            ("Kulith", "mr", "latin"),
            ("कुळीथ", "mr", "devanagari"),
            ("कुलथी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="cowpea",
        english_name="Cowpea (Chavali)",
        scientific_name="Vigna unguiculata",
        marathi_name="चवळी",
        hindi_name="लोबिया",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("chavali", "lobia"),
        aliases=(
            ("Cowpea", "en", "latin"),
            ("Chavali", "mr", "latin"),
            ("चवळी", "mr", "devanagari"),
            ("लोबिया", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="lentil",
        english_name="Lentil (Masoor)",
        scientific_name="Lens culinaris",
        marathi_name="मसूर",
        hindi_name="मसूर",
        category="Pulses",
        cycle_type="annual_seasonal",
        legacy_ids=("masoor",),
        aliases=(
            ("Lentil", "en", "latin"),
            ("Masoor", "hi", "latin"),
            ("मसूर", "mr", "devanagari"),
            ("मसूर", "hi", "devanagari"),
        ),
    ),
    # ── Oilseeds (9) ──
    CanonicalCropSpec(
        canonical_code="soybean",
        english_name="Soybean",
        scientific_name="Glycine max",
        marathi_name="सोयाबीन",
        hindi_name="सोयाबीन",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        crop_catalog_id="soybean",
        legacy_ids=("soyabean",),
        aliases=(
            ("Soyabean", "en", "latin"),
            ("Soybean", "en", "latin"),
            ("Soyabean(Bhat)", "en", "latin"),
            ("सोयाबीन", "mr", "devanagari"),
            ("सोयाबीन", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="groundnut",
        english_name="Groundnut (Peanut)",
        scientific_name="Arachis hypogaea",
        marathi_name="भुईमूग",
        hindi_name="मूंगफली",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        crop_catalog_id="groundnut",
        legacy_ids=("peanut",),
        aliases=(
            ("Groundnut", "en", "latin"),
            ("Peanut", "en", "latin"),
            ("भुईमूग", "mr", "devanagari"),
            ("मूंगफली", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sunflower",
        english_name="Sunflower",
        scientific_name="Helianthus annuus",
        marathi_name="सूर्यफूल",
        hindi_name="सूरजमुखी",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        aliases=(
            ("Sunflower", "en", "latin"),
            ("सूर्यफूल", "mr", "devanagari"),
            ("सूरजमुखी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="safflower",
        english_name="Safflower (Kardi)",
        scientific_name="Carthamus tinctorius",
        marathi_name="करडई",
        hindi_name="कुसुम",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("kardi",),
        aliases=(
            ("Safflower", "en", "latin"),
            ("Kardi", "mr", "latin"),
            ("करडई", "mr", "devanagari"),
            ("कुसुम", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sesame",
        english_name="Sesame (Sesamum / Til)",
        scientific_name="Sesamum indicum",
        marathi_name="तीळ",
        hindi_name="तिल",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("sesamum", "til"),
        aliases=(
            ("Sesame", "en", "latin"),
            ("Sesamum", "en", "latin"),
            ("Til", "hi", "latin"),
            ("तीळ", "mr", "devanagari"),
            ("तिल", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="linseed",
        english_name="Linseed (Jawas / Alsi)",
        scientific_name="Linum usitatissimum",
        marathi_name="जवस",
        hindi_name="अलसी",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("alsi", "jawas"),
        aliases=(
            ("Linseed", "en", "latin"),
            ("Alsi", "hi", "latin"),
            ("जवस", "mr", "devanagari"),
            ("अलसी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="niger_seed",
        english_name="Niger Seed (Karale)",
        scientific_name="Guizotia abyssinica",
        marathi_name="कारळे",
        hindi_name="रामतिल",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("niger", "karale"),
        aliases=(
            ("Niger seed", "en", "latin"),
            ("Karale", "mr", "latin"),
            ("कारळे", "mr", "devanagari"),
            ("रामतिल", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="castor_seed",
        english_name="Castor Seed",
        scientific_name="Ricinus communis",
        marathi_name="एरंडी",
        hindi_name="अरंडी",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("castor",),
        aliases=(
            ("Castor seed", "en", "latin"),
            ("Castor", "en", "latin"),
            ("एरंडी", "mr", "devanagari"),
            ("अरंडी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="rapeseed_mustard",
        english_name="Rapeseed & Mustard",
        scientific_name="Brassica juncea",
        marathi_name="मोहरी",
        hindi_name="सरसों",
        category="Oilseeds",
        cycle_type="annual_seasonal",
        legacy_ids=("mustard",),
        aliases=(
            ("Rapeseed &Mustard", "en", "latin"),
            ("Mustard", "en", "latin"),
            ("मोहरी", "mr", "devanagari"),
            ("सरसों", "hi", "devanagari"),
        ),
    ),
    # ── Cash Crops (3) ──
    CanonicalCropSpec(
        canonical_code="cotton",
        english_name="Cotton",
        scientific_name="Gossypium hirsutum",
        marathi_name="कापूस",
        hindi_name="कपास",
        category="Cash Crops",
        cycle_type="annual_seasonal",
        crop_catalog_id="cotton",
        aliases=(
            ("Cotton(lint)", "en", "latin"),
            ("Cotton", "en", "latin"),
            ("Kapas", "mr", "latin"),
            ("कापूस", "mr", "devanagari"),
            ("कपास", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sugarcane",
        english_name="Sugarcane",
        scientific_name="Saccharum officinarum",
        marathi_name="ऊस",
        hindi_name="गन्ना",
        category="Cash Crops",
        cycle_type="annual_seasonal",
        crop_catalog_id="sugarcane",
        aliases=(
            ("Sugarcane", "en", "latin"),
            ("Cane", "en", "latin"),
            ("ऊस", "mr", "devanagari"),
            ("गन्ना", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="tobacco",
        english_name="Tobacco",
        scientific_name="Nicotiana tabacum",
        marathi_name="तंबाखू",
        hindi_name="तंबाकू",
        category="Cash Crops",
        cycle_type="annual_seasonal",
        aliases=(
            ("Tobacco", "en", "latin"),
            ("तंबाखू", "mr", "devanagari"),
            ("तंबाकू", "hi", "devanagari"),
        ),
    ),
    # ── Vegetables (10) ──
    CanonicalCropSpec(
        canonical_code="onion",
        english_name="Onion",
        scientific_name="Allium cepa",
        marathi_name="कांदा",
        hindi_name="प्याज",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Onion", "en", "latin"),
            ("कांदा", "mr", "devanagari"),
            ("प्याज", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="tomato",
        english_name="Tomato",
        scientific_name="Solanum lycopersicum",
        marathi_name="टोमॅटो",
        hindi_name="टमाटर",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Tomato", "en", "latin"),
            ("टोमॅटो", "mr", "devanagari"),
            ("टमाटर", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="brinjal",
        english_name="Brinjal (Eggplant)",
        scientific_name="Solanum melongena",
        marathi_name="वांगी",
        hindi_name="बैंगन",
        category="Vegetables",
        cycle_type="annual_seasonal",
        legacy_ids=("eggplant",),
        aliases=(
            ("Brinjal", "en", "latin"),
            ("Eggplant", "en", "latin"),
            ("वांगी", "mr", "devanagari"),
            ("बैंगन", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="chilli",
        english_name="Chilli",
        scientific_name="Capsicum annuum",
        marathi_name="मिरची",
        hindi_name="मिर्च",
        category="Vegetables",
        cycle_type="annual_seasonal",
        legacy_ids=("chillies",),
        aliases=(
            ("Chilli", "en", "latin"),
            ("Chillies", "en", "latin"),
            ("मिरची", "mr", "devanagari"),
            ("मिर्च", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="potato",
        english_name="Potato",
        scientific_name="Solanum tuberosum",
        marathi_name="बटाटा",
        hindi_name="आलू",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Potato", "en", "latin"),
            ("बटाटा", "mr", "devanagari"),
            ("आलू", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="garlic",
        english_name="Garlic",
        scientific_name="Allium sativum",
        marathi_name="लसूण",
        hindi_name="लहसुन",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Garlic", "en", "latin"),
            ("लसूण", "mr", "devanagari"),
            ("लहसुन", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="okra",
        english_name="Okra (Bhendi)",
        scientific_name="Abelmoschus esculentus",
        marathi_name="भेंडी",
        hindi_name="भिंडी",
        category="Vegetables",
        cycle_type="annual_seasonal",
        legacy_ids=("bhendi", "bhindi"),
        aliases=(
            ("Okra", "en", "latin"),
            ("Bhendi", "mr", "latin"),
            ("भेंडी", "mr", "devanagari"),
            ("भिंडी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="cabbage",
        english_name="Cabbage",
        scientific_name="Brassica oleracea var. capitata",
        marathi_name="कोबी",
        hindi_name="पत्तागोभी",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Cabbage", "en", "latin"),
            ("कोबी", "mr", "devanagari"),
            ("पत्तागोभी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="cauliflower",
        english_name="Cauliflower",
        scientific_name="Brassica oleracea var. botrytis",
        marathi_name="फुलकोबी",
        hindi_name="फूलगोभी",
        category="Vegetables",
        cycle_type="annual_seasonal",
        aliases=(
            ("Cauliflower", "en", "latin"),
            ("फुलकोबी", "mr", "devanagari"),
            ("फूलगोभी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="bitter_gourd",
        english_name="Bitter Gourd (Karla)",
        scientific_name="Momordica charantia",
        marathi_name="कारले",
        hindi_name="करेला",
        category="Vegetables",
        cycle_type="annual_seasonal",
        legacy_ids=("karla",),
        aliases=(
            ("Bitter Gourd", "en", "latin"),
            ("कारले", "mr", "devanagari"),
            ("करेला", "hi", "devanagari"),
        ),
    ),
    # ── Fruits (Perennial / Horticultural, 11) ──
    CanonicalCropSpec(
        canonical_code="grapes",
        english_name="Grapes",
        scientific_name="Vitis vinifera",
        marathi_name="द्राक्षे",
        hindi_name="अंगूर",
        category="Fruits",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Grapes", "en", "latin"),
            ("द्राक्षे", "mr", "devanagari"),
            ("अंगूर", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="pomegranate",
        english_name="Pomegranate",
        scientific_name="Punica granatum",
        marathi_name="डाळिंब",
        hindi_name="अनार",
        category="Fruits",
        cycle_type="perennial_horticultural",
        crop_catalog_id="pomegranate",
        aliases=(
            ("Pomegranate", "en", "latin"),
            ("डाळिंब", "mr", "devanagari"),
            ("अनार", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="banana",
        english_name="Banana",
        scientific_name="Musa paradisiaca",
        marathi_name="केळी",
        hindi_name="केला",
        category="Fruits",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Banana", "en", "latin"),
            ("केळी", "mr", "devanagari"),
            ("केला", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="mango",
        english_name="Mango",
        scientific_name="Mangifera indica",
        marathi_name="आंबा",
        hindi_name="आम",
        category="Fruits",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Mango", "en", "latin"),
            ("आंबा", "mr", "devanagari"),
            ("आम", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="nagpur_orange",
        english_name="Mandarin / Nagpur Orange (Santra)",
        scientific_name="Citrus reticulata",
        marathi_name="संत्री",
        hindi_name="संतरा",
        category="Fruits",
        cycle_type="perennial_horticultural",
        legacy_ids=("mandarin", "orange", "santra"),
        aliases=(
            ("Orange", "en", "latin"),
            ("Nagpur Orange", "en", "latin"),
            ("Mandarin", "en", "latin"),
            ("Santra", "mr", "latin"),
            ("संत्री", "mr", "devanagari"),
            ("संतरा", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sweet_lime",
        english_name="Sweet Lime / Sweet Orange (Mosambi)",
        scientific_name="Citrus sinensis",
        marathi_name="मोसंबी",
        hindi_name="मौसंबी",
        category="Fruits",
        cycle_type="perennial_horticultural",
        legacy_ids=("sweet_orange", "mosambi"),
        aliases=(
            ("Sweet Lime", "en", "latin"),
            ("Sweet Orange", "en", "latin"),
            ("Mosambi", "mr", "latin"),
            ("मोसंबी", "mr", "devanagari"),
            ("मौसंबी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="guava",
        english_name="Guava (Peru / Amrud)",
        scientific_name="Psidium guajava",
        marathi_name="पेरू",
        hindi_name="अमरूद",
        category="Fruits",
        cycle_type="perennial_horticultural",
        legacy_ids=("peru",),
        aliases=(
            ("Guava", "en", "latin"),
            ("Peru", "mr", "latin"),
            ("पेरू", "mr", "devanagari"),
            ("अमरूद", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="papaya",
        english_name="Papaya",
        scientific_name="Carica papaya",
        marathi_name="पपई",
        hindi_name="पपीता",
        category="Fruits",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Papaya", "en", "latin"),
            ("पपई", "mr", "devanagari"),
            ("पपीता", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="cashew",
        english_name="Cashew",
        scientific_name="Anacardium occidentale",
        marathi_name="काजू",
        hindi_name="काजू",
        category="Fruits",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Cashew", "en", "latin"),
            ("Cashewnut", "en", "latin"),
            ("काजू", "mr", "devanagari"),
            ("काजू", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="custard_apple",
        english_name="Custard Apple (Sitaphal)",
        scientific_name="Annona squamosa",
        marathi_name="सीताफळ",
        hindi_name="शरीफा",
        category="Fruits",
        cycle_type="perennial_horticultural",
        legacy_ids=("sitaphal",),
        aliases=(
            ("Custard Apple", "en", "latin"),
            ("Sitaphal", "mr", "latin"),
            ("सीताफळ", "mr", "devanagari"),
            ("शरीफा", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="sapota",
        english_name="Sapota (Chikoo)",
        scientific_name="Manilkara zapota",
        marathi_name="चिकू",
        hindi_name="चीकू",
        category="Fruits",
        cycle_type="perennial_horticultural",
        legacy_ids=("chikoo",),
        aliases=(
            ("Sapota", "en", "latin"),
            ("Chikoo", "mr", "latin"),
            ("चिकू", "mr", "devanagari"),
            ("चीकू", "hi", "devanagari"),
        ),
    ),
    # ── Spices & Plantation (5) ──
    CanonicalCropSpec(
        canonical_code="turmeric",
        english_name="Turmeric",
        scientific_name="Curcuma longa",
        marathi_name="हळद",
        hindi_name="हल्दी",
        category="Spices & Plantation",
        cycle_type="annual_seasonal",
        aliases=(
            ("Turmeric", "en", "latin"),
            ("हळद", "mr", "devanagari"),
            ("हल्दी", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="ginger",
        english_name="Ginger",
        scientific_name="Zingiber officinale",
        marathi_name="आले",
        hindi_name="अदरक",
        category="Spices & Plantation",
        cycle_type="annual_seasonal",
        aliases=(
            ("Ginger", "en", "latin"),
            ("आले", "mr", "devanagari"),
            ("अदरक", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="coriander",
        english_name="Coriander",
        scientific_name="Coriandrum sativum",
        marathi_name="कोथिंबीर / धणे",
        hindi_name="धनिया",
        category="Spices & Plantation",
        cycle_type="annual_seasonal",
        aliases=(
            ("Coriander", "en", "latin"),
            ("कोथिंबीर", "mr", "devanagari"),
            ("धनिया", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="coconut",
        english_name="Coconut",
        scientific_name="Cocos nucifera",
        marathi_name="नारळ",
        hindi_name="नारियल",
        category="Spices & Plantation",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Coconut", "en", "latin"),
            ("नारळ", "mr", "devanagari"),
            ("नारियल", "hi", "devanagari"),
        ),
    ),
    CanonicalCropSpec(
        canonical_code="arecanut",
        english_name="Arecanut (Betel Nut)",
        scientific_name="Areca catechu",
        marathi_name="सुपारी",
        hindi_name="सुपारी",
        category="Spices & Plantation",
        cycle_type="perennial_horticultural",
        aliases=(
            ("Arecanut", "en", "latin"),
            ("सुपारी", "mr", "devanagari"),
            ("सुपारी", "hi", "devanagari"),
        ),
    ),
)

# Aggregate or ambiguous labels that MUST NOT be auto-merged into a single canonical crop
EXPLICIT_AMBIGUOUS_ALIASES: Dict[str, List[str]] = {
    "other kharif pulses": ["pigeon_pea", "green_gram", "black_gram"],
    "other rabi pulses": ["chickpea", "lentil"],
    "other summer pulses": ["green_gram", "black_gram"],
    "other cereals": ["sorghum", "bajra", "maize", "wheat", "rice", "finger_millet"],
    "small millets": ["finger_millet"],
    "other oilseeds": [
        "soybean",
        "groundnut",
        "safflower",
        "sunflower",
        "sesame",
        "linseed",
        "niger_seed",
        "castor_seed",
    ],
    "dal": ["pigeon_pea", "chickpea", "green_gram", "black_gram", "lentil"],
    "millet": ["bajra", "sorghum", "finger_millet"],
    "citrus": ["nagpur_orange", "sweet_lime"],
}


def normalize_crop_name(raw_name: str) -> str:
    text = unicodedata.normalize("NFKC", raw_name or "").strip().lower()
    text = re.sub(r"\s+", " ", text)
    return text


CANONICAL_CROP_BY_CODE: Dict[str, CanonicalCropSpec] = {
    c.canonical_code: c for c in MAHARASHTRA_CANONICAL_CROPS
}

_IDENTIFIER_LOOKUP: Dict[str, str] = {}
for _spec in MAHARASHTRA_CANONICAL_CROPS:
    _IDENTIFIER_LOOKUP[normalize_crop_name(_spec.canonical_code)] = _spec.canonical_code
    if _spec.crop_catalog_id:
        _IDENTIFIER_LOOKUP[normalize_crop_name(_spec.crop_catalog_id)] = _spec.canonical_code
    for _legacy in _spec.legacy_ids:
        _IDENTIFIER_LOOKUP[normalize_crop_name(_legacy)] = _spec.canonical_code
    for _raw_alias, _lang, _script in _spec.aliases:
        _norm = normalize_crop_name(_raw_alias)
        if _norm not in EXPLICIT_AMBIGUOUS_ALIASES and _norm not in _IDENTIFIER_LOOKUP:
            _IDENTIFIER_LOOKUP[_norm] = _spec.canonical_code

# Backward-compatible export name used by Phase 2 crop_aliases seeding
CANONICAL_CROP_SEEDS = MAHARASHTRA_CANONICAL_CROPS


def resolve_canonical_crop_id(
    identifier_or_alias: Optional[str],
    db: Any = None,
) -> Optional[str]:
    """Resolve an immutable canonical crop_code from a canonical ID, legacy ID, or exact verified alias.

    Never fuzzy-matches or auto-merges ambiguous aggregate terms.
    """
    if not identifier_or_alias or not str(identifier_or_alias).strip():
        return None
    norm = normalize_crop_name(str(identifier_or_alias))
    if norm in EXPLICIT_AMBIGUOUS_ALIASES:
        return None

    direct = _IDENTIFIER_LOOKUP.get(norm)
    if direct:
        return direct

    if db is not None:
        from cropnet.services.api.app.models.data_foundation import (
            CanonicalCropIdentityModel,
            CropAliasMappingModel,
        )

        row = (
            db.query(CropAliasMappingModel)
            .filter(
                CropAliasMappingModel.normalized_name == norm,
                CropAliasMappingModel.mapping_status == "approved",
            )
            .first()
        )
        if row and row.canonical_crop_id:
            crop = (
                db.query(CanonicalCropIdentityModel)
                .filter(CanonicalCropIdentityModel.id == row.canonical_crop_id)
                .first()
            )
            if crop:
                return crop.canonical_code
    return None


def get_canonical_crop_spec(identifier_or_alias: Optional[str]) -> Optional[CanonicalCropSpec]:
    code = resolve_canonical_crop_id(identifier_or_alias)
    return CANONICAL_CROP_BY_CODE.get(code) if code else None


def get_legacy_aliases_for_canonical(canonical_code: str) -> Tuple[str, ...]:
    spec = CANONICAL_CROP_BY_CODE.get(canonical_code)
    return spec.legacy_ids if spec else ()
