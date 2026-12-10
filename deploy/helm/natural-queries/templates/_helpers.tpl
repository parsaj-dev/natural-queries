{{- define "nq.fullname" -}}
{{- printf "%s" .Release.Name | trunc 63 | trimSuffix "-" -}}
{{- end -}}

{{- define "nq.labels" -}}
app.kubernetes.io/name: natural-queries
app.kubernetes.io/instance: {{ .Release.Name }}
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end -}}

{{- define "nq.selectorLabels" -}}
app.kubernetes.io/name: natural-queries
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "nq.redisName" -}}
{{- printf "%s-redis" (include "nq.fullname" .) -}}
{{- end -}}

{{- define "nq.workerName" -}}
{{- printf "%s-worker" (include "nq.fullname" .) -}}
{{- end -}}

{{/* A different app name keeps the API Service from selecting these pods. */}}
{{- define "nq.redisSelectorLabels" -}}
app.kubernetes.io/name: natural-queries-redis
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{- define "nq.workerSelectorLabels" -}}
app.kubernetes.io/name: natural-queries-worker
app.kubernetes.io/instance: {{ .Release.Name }}
{{- end -}}

{{/* Empty when no Redis is configured: the queue is then disabled. */}}
{{- define "nq.redisUrl" -}}
{{- if .Values.redis.externalUrl -}}
{{- .Values.redis.externalUrl -}}
{{- else if .Values.redis.enabled -}}
{{- printf "redis://%s:6379/0" (include "nq.redisName" .) -}}
{{- end -}}
{{- end -}}
