from __future__ import annotations

from typing import Dict

from ..plugin_base import BasePlugin
from .amplicon_plugins import (AmpliconDiffAbundPlugin, AmpliconDiversityPlugin,
                               AmpliconFeatureQcPlugin, AmpliconRawQcDenoisePlugin)
from .core_plugins import CoreCrossmodalAlignPlugin, CoreCvDesignPlugin, CoreIngestProfilePlugin
from .geo_plugins import GeoLandsatC2SrPrepPlugin, GeoSentinel2SrPrepPlugin, GeoStacDiscoverExtractPlugin
from .ms_plugins import MsIcpmsCalQcPlugin, MsLcmsUntargetedPreprocessPlugin, MsMzmlIngestQcPlugin
from .plate_fluor_plugins import PlateFluorEnzymeKineticsPlugin
from .spectra_plugins import EemParafacPlugin, UvVisQcIndexPlugin
from .stat_plugins import StatGamPlugin, StatGlmPlugin, StatMlPlugin, StatSemCbPlugin, StatSemPiecewisePlugin


def get_plugin_registry() -> Dict[str, BasePlugin]:
    instances = [
        CoreIngestProfilePlugin(),
        CoreCrossmodalAlignPlugin(),
        CoreCvDesignPlugin(),
        AmpliconFeatureQcPlugin(),
        AmpliconDiversityPlugin(),
        AmpliconDiffAbundPlugin(),
        AmpliconRawQcDenoisePlugin(),
        MsIcpmsCalQcPlugin(),
        MsMzmlIngestQcPlugin(),
        MsLcmsUntargetedPreprocessPlugin(),
        GeoStacDiscoverExtractPlugin(),
        GeoLandsatC2SrPrepPlugin(),
        GeoSentinel2SrPrepPlugin(),
        UvVisQcIndexPlugin(),
        EemParafacPlugin(),
        PlateFluorEnzymeKineticsPlugin(),
        StatGlmPlugin(),
        StatGamPlugin(),
        StatMlPlugin(),
        StatSemCbPlugin(),
        StatSemPiecewisePlugin(),
    ]
    return {p.plugin_id: p for p in instances}


PLUGIN_REGISTRY = get_plugin_registry()
