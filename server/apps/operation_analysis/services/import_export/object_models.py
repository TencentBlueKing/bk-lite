from apps.operation_analysis.constants.import_export import ObjectType
from apps.operation_analysis.models.datasource_models import DataSourceAPIModel, NameSpace
from apps.operation_analysis.models.models import Architecture, Dashboard, NetworkTopology, Report, Screen, Topology

OBJECT_MODELS = {
    ObjectType.DASHBOARD: Dashboard,
    ObjectType.TOPOLOGY: Topology,
    ObjectType.ARCHITECTURE: Architecture,
    ObjectType.SCREEN: Screen,
    ObjectType.REPORT: Report,
    ObjectType.NETWORK_TOPOLOGY: NetworkTopology,
    ObjectType.DATASOURCE: DataSourceAPIModel,
    ObjectType.NAMESPACE: NameSpace,
}
