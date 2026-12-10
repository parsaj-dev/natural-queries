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
