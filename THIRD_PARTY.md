# Dependency and asset provenance

The library preview uses aiohttp and Pillow, installed independently. Its sample landscapes are original inline vector drawings. The conversational backend references the packages listed in `requirements-neural.txt` and an independently installed GPU build of PyTorch. The browser uses its own audio and canvas APIs. No Python wheels, browser runtimes or external CLI executables are bundled.

The neural adapters expect compatible graph layouts from the [Ditto project](https://github.com/antgroup/ditto-talkinghead). The upstream registration source and checkpoint bundle are separate dependencies. Review their licenses and the licenses of all constituent models. The [InsightFace licensing notes](https://github.com/deepinsight/insightface#license) explain why a code license alone does not establish rights to pretrained weights. No commercial rights to model weights are asserted here.

The speech recognizer, phoneme classifier, portrait matting model and their conversions need their own provenance review. No model downloads or remote worker admission scripts are included. Provider usage and billing are subject to the respective provider terms. Do not redistribute a likeness, recording, template or checkpoint without the necessary rights.
