#!/usr/bin/env python3
"""Generates Grafana dashboards-as-code: platform/dashboards/*.json and platform/monitoring-config/dashboards.yaml
(ConfigMaps labelled grafana_dashboard=1, auto-loaded by the Grafana sidecar). Re-run after editing, then commit."""
import json, os, yaml
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
DS = {"type": "prometheus", "uid": "${datasource}"}
NS = 'namespace=~"$namespace"'

def panel(i, title, exprs, x, y, w=8, h=7, kind="timeseries", unit="short", legend="{{pod}}", desc=""):
    p = {"id": i, "title": title, "type": kind, "description": desc, "datasource": DS,
         "gridPos": {"x": x, "y": y, "w": w, "h": h},
         "targets": [{"refId": chr(65 + n), "expr": e, "legendFormat": (legend if kind == "timeseries" else ""), "datasource": DS}
                     for n, e in enumerate(exprs)],
         "fieldConfig": {"defaults": {"unit": unit}, "overrides": []}}
    if kind == "stat":
        p["options"] = {"reduceOptions": {"calcs": ["lastNotNull"]}, "colorMode": "background", "graphMode": "none"}
    return p

def variables(with_ns=True):
    v = [{"name": "datasource", "type": "datasource", "query": "prometheus", "current": {}, "hide": 0}]
    if with_ns:
        v.append({"name": "namespace", "label": "Namespace", "type": "query", "datasource": DS,
                  "query": {"query": 'label_values(kube_pod_info{namespace=~"novabank-.*"}, namespace)', "refId": "ns"},
                  "includeAll": True, "multi": True, "current": {"text": "All", "value": "$__all"}, "refresh": 2})
    return {"list": v}

def dash(uid, title, panels, with_ns=True, tags=None):
    return {"uid": uid, "title": title, "tags": ["nova-bank"] + (tags or []), "timezone": "browser",
            "schemaVersion": 39, "version": 1, "refresh": "30s", "time": {"from": "now-3h", "to": "now"},
            "templating": variables(with_ns), "panels": panels, "editable": True}

# ---------------- 1. Service health (golden signals for a pod-based app without app-level metrics)
svc = [
 panel(1, "Pods Ready", [f'sum(kube_pod_status_ready{{{NS},condition="true"}})'], 0, 0, 4, 4, "stat"),
 panel(2, "Pods Not Ready", [f'sum(kube_pod_status_ready{{{NS},condition="false"}})'], 4, 0, 4, 4, "stat"),
 panel(3, "Restarts (1h)", [f'sum(increase(kube_pod_container_status_restarts_total{{{NS}}}[1h]))'], 8, 0, 4, 4, "stat"),
 panel(4, "OOMKilled (current)", [f'sum(kube_pod_container_status_last_terminated_reason{{{NS},reason="OOMKilled"}})'], 12, 0, 4, 4, "stat"),
 panel(5, "Image pull errors", [f'sum(kube_pod_container_status_waiting_reason{{{NS},reason=~"ImagePullBackOff|ErrImagePull"}})'], 16, 0, 4, 4, "stat"),
 panel(6, "Firing alerts (novabank)", ['count(ALERTS{alertstate="firing",namespace=~"novabank-.*"}) or vector(0)'], 20, 0, 4, 4, "stat"),
 panel(7, "Availability: replicas available / desired", [f'sum by (deployment) (kube_deployment_status_replicas_available{{{NS}}}) / sum by (deployment) (kube_deployment_spec_replicas{{{NS}}})'], 0, 4, 12, 7, unit="percentunit", legend="{{deployment}}"),
 panel(8, "Container restarts by pod", [f'sum by (pod) (increase(kube_pod_container_status_restarts_total{{{NS}}}[10m]))'], 12, 4, 12, 7),
 panel(9, "CPU usage vs request (per pod)", [f'sum by (pod) (rate(container_cpu_usage_seconds_total{{{NS},container!=""}}[5m]))',
                                              f'sum by (pod) (kube_pod_container_resource_requests{{{NS},resource="cpu"}})'], 0, 11, 12, 8, unit="cores", legend="{{pod}}"),
 panel(10, "Memory working set vs limit", [f'sum by (pod) (container_memory_working_set_bytes{{{NS},container!=""}})',
                                             f'sum by (pod) (kube_pod_container_resource_limits{{{NS},resource="memory"}})'], 12, 11, 12, 8, unit="bytes"),
 panel(11, "Memory % of limit (OOM risk >90%)", [f'max by (pod) (container_memory_working_set_bytes{{{NS},container!=""}}) / on (pod) group_left() max by (pod) (kube_pod_container_resource_limits{{{NS},resource="memory"}})'], 0, 19, 12, 7, unit="percentunit"),
 panel(12, "Network I/O per pod", [f'sum by (pod) (rate(container_network_receive_bytes_total{{{NS}}}[5m]))',
                                     f'-sum by (pod) (rate(container_network_transmit_bytes_total{{{NS}}}[5m]))'], 12, 19, 12, 7, unit="Bps"),
 panel(13, "HPA current vs desired replicas", [f'kube_horizontalpodautoscaler_status_current_replicas{{{NS}}}',
                                                 f'kube_horizontalpodautoscaler_status_desired_replicas{{{NS}}}'], 0, 26, 12, 7, legend="{{horizontalpodautoscaler}}"),
 panel(14, "Pod phase (Pending / Failed)", [f'sum by (phase) (kube_pod_status_phase{{{NS},phase=~"Pending|Failed|Unknown"}})'], 12, 26, 12, 7, legend="{{phase}}"),
]
# ---------------- 2. Cluster & nodes
node = [
 panel(1, "Nodes Ready", ['sum(kube_node_status_condition{condition="Ready",status="true"})'], 0, 0, 4, 4, "stat"),
 panel(2, "Nodes NotReady", ['sum(kube_node_status_condition{condition="Ready",status="false"})'], 4, 0, 4, 4, "stat"),
 panel(3, "Pods running", ['sum(kube_pod_status_phase{phase="Running"})'], 8, 0, 4, 4, "stat"),
 panel(4, "Memory pressure nodes", ['sum(kube_node_status_condition{condition="MemoryPressure",status="true"})'], 12, 0, 4, 4, "stat"),
 panel(5, "Disk pressure nodes", ['sum(kube_node_status_condition{condition="DiskPressure",status="true"})'], 16, 0, 4, 4, "stat"),
 panel(6, "Evicted / Failed pods", ['sum(kube_pod_status_phase{phase="Failed"}) or vector(0)'], 20, 0, 4, 4, "stat"),
 panel(7, "Node CPU utilisation", ['1 - avg by (instance) (rate(node_cpu_seconds_total{mode="idle"}[5m]))'], 0, 4, 12, 8, unit="percentunit", legend="{{instance}}"),
 panel(8, "Node memory utilisation", ['1 - (node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes)'], 12, 4, 12, 8, unit="percentunit", legend="{{instance}}"),
 panel(9, "Node disk used (root)", ['1 - (node_filesystem_avail_bytes{mountpoint="/",fstype!="rootfs"} / node_filesystem_size_bytes{mountpoint="/",fstype!="rootfs"})'], 0, 12, 12, 7, unit="percentunit", legend="{{instance}}"),
 panel(10, "Pods per node", ['count by (node) (kube_pod_info)'], 12, 12, 12, 7, legend="{{node}}"),
 panel(11, "CPU requests vs allocatable (cluster)", ['sum(kube_pod_container_resource_requests{resource="cpu"})', 'sum(kube_node_status_allocatable{resource="cpu"})'], 0, 19, 12, 7, unit="cores", legend="cpu"),
 panel(12, "Memory requests vs allocatable (cluster)", ['sum(kube_pod_container_resource_requests{resource="memory"})', 'sum(kube_node_status_allocatable{resource="memory"})'], 12, 19, 12, 7, unit="bytes", legend="memory"),
 panel(13, "PVC usage (Prometheus / Postgres volumes)", ['kubelet_volume_stats_used_bytes / kubelet_volume_stats_capacity_bytes'], 0, 26, 12, 7, unit="percentunit", legend="{{namespace}}/{{persistentvolumeclaim}}"),
 panel(14, "Prometheus targets down", ['count(up == 0) or vector(0)'], 12, 26, 12, 7, legend="down"),
]
# ---------------- 3. Release & incident view (ties dashboards to the GitOps flow + alert classes)
rel = [
 panel(1, "Firing alerts by class", ['count by (alertname) (ALERTS{alertstate="firing",namespace=~"novabank-.*"})'], 0, 0, 12, 8, legend="{{alertname}}"),
 panel(2, "Alerts firing (all)", ['sum by (severity) (ALERTS{alertstate="firing"})'], 12, 0, 12, 8, legend="{{severity}}"),
 panel(3, "Rollout in progress (updated vs desired)", [f'kube_deployment_status_replicas_updated{{{NS}}}', f'kube_deployment_spec_replicas{{{NS}}}'], 0, 8, 12, 8, legend="{{deployment}}",
       desc="During a release the updated line climbs to the desired line; a flat line = stuck rollout."),
 panel(4, "Deployment generation changes (releases)", [f'changes(kube_deployment_status_observed_generation{{{NS}}}[1h])'], 12, 8, 12, 8, legend="{{deployment}}",
       desc="Each step = a spec change applied by ArgoCD (new image tag, config)."),
 panel(5, "Unavailable replicas", [f'kube_deployment_status_replicas_unavailable{{{NS}}}'], 0, 16, 12, 7, legend="{{deployment}}"),
 panel(6, "Waiting reasons (CrashLoop / ImagePull / CreateContainerConfigError)", [f'sum by (reason) (kube_pod_container_status_waiting_reason{{{NS}}})'], 12, 16, 12, 7, legend="{{reason}}"),
 panel(7, "Last terminated reason", [f'sum by (reason) (kube_pod_container_status_last_terminated_reason{{{NS}}})'], 0, 23, 12, 7, legend="{{reason}}"),
 panel(8, "Pods not ready >5m (probe failures)", [f'sum by (pod) (kube_pod_status_ready{{{NS},condition="false"}})'], 12, 23, 12, 7),
]
dashboards = [("nova-service-health", "Nova Bank / Service Health", svc, True, ["services"]),
              ("nova-cluster-nodes", "Nova Bank / Cluster & Nodes", node, False, ["infra"]),
              ("nova-release-incident", "Nova Bank / Release & Incident", rel, True, ["release", "incident"])]
cms = []
os.makedirs(os.path.join(ROOT, "platform/dashboards"), exist_ok=True)
for uid, title, panels, ns, tags in dashboards:
    d = dash(uid, title, panels, ns, tags)
    js = json.dumps(d, indent=1)
    open(os.path.join(ROOT, f"platform/dashboards/{uid}.json"), "w").write(js)
    cms.append({"apiVersion": "v1", "kind": "ConfigMap",
                "metadata": {"name": f"dashboard-{uid}", "namespace": "monitoring",
                             "labels": {"grafana_dashboard": "1"}, "annotations": {"grafana_folder": "Nova Bank"}},
                "data": {f"{uid}.json": js}})
with open(os.path.join(ROOT, "platform/monitoring-config/dashboards.yaml"), "w") as f:
    f.write("# GENERATED by tools/gen-dashboards.py - do not hand-edit\n")
    yaml.safe_dump_all(cms, f, default_flow_style=False, width=1000)
print("generated", len(cms), "dashboards")
