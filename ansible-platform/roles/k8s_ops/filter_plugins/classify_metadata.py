"""Extrae referencias de manifiestos sin conservar sus contenidos."""
import yaml


def classify_metadata(text, namespace):
    result = []
    try:
        for index, doc in enumerate(yaml.safe_load_all(text)):
            if doc is None:
                continue
            if not isinstance(doc, dict) or not isinstance(doc.get('metadata'), dict):
                raise ValueError('documento o metadata inválido')
            metadata = doc['metadata']
            result.append({'index': index, 'kind': doc.get('kind', ''),
                           'apiVersion': doc.get('apiVersion', ''),
                           'name': metadata.get('name', ''),
                           'namespace': metadata.get('namespace', namespace)})
    except (yaml.YAMLError, ValueError, TypeError):
        return {'valid': False, 'documents': []}
    return {'valid': True, 'documents': result}


class FilterModule:
    def filters(self):
        return {'k8s_classify_metadata': classify_metadata}
