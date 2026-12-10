# Evidence: Natural Queries on kind (captured 2026-12-10)

```
$ kubectl get nodes
NAME               STATUS   ROLES           AGE   VERSION
nq-control-plane   Ready    control-plane   95s   v1.37.0
```

```
$ kubectl get deploy,svc,hpa,pdb,pods
NAME                 READY   UP-TO-DATE   AVAILABLE   AGE
deployment.apps/nq   1/1     1            1           16s

NAME                 TYPE        CLUSTER-IP     EXTERNAL-IP   PORT(S)   AGE
service/kubernetes   ClusterIP   10.96.0.1      <none>        443/TCP   95s
service/nq           ClusterIP   10.96.159.11   <none>        80/TCP    31s

NAME                                     REFERENCE       TARGETS              MINPODS   MAXPODS   REPLICAS   AGE
horizontalpodautoscaler.autoscaling/nq   Deployment/nq   cpu: <unknown>/70%   1         3         1          31s

NAME                            MIN AVAILABLE   MAX UNAVAILABLE   ALLOWED DISRUPTIONS   AGE
poddisruptionbudget.policy/nq   1               N/A               0                     31s

NAME                      READY   STATUS    RESTARTS   AGE
pod/nq-58ccb8ff4b-j2bbw   1/1     Running   0          15s
```

```
$ kubectl get pod -l app.kubernetes.io/name=natural-queries -o jsonpath='{.items[0].spec.securityContext}'
{"runAsGroup":10001,"runAsNonRoot":true,"runAsUser":10001,"seccompProfile":{"type":"RuntimeDefault"}}```

```
$ kubectl exec deploy/nq -- id
uid=10001 gid=10001 groups=10001
```

```
$ helm test nq
NAME: nq
LAST DEPLOYED: Thu Dec 10 02:57:58 2026
NAMESPACE: default
STATUS: deployed
REVISION: 2
DESCRIPTION: Upgrade complete
TEST SUITE:     nq-test
Last Started:   Thu Dec 10 02:58:15 2026
Last Completed: Thu Dec 10 02:58:18 2026
Phase:          Succeeded
```

## Rolling update (maxUnavailable 0)

```
$ helm upgrade nq ../helm/natural-queries --reuse-values --set podAnnotations.rollout=v2
Release "nq" has been upgraded. Happy Helming!
NAME: nq
LAST DEPLOYED: Thu Dec 10 02:58:18 2026
NAMESPACE: default
STATUS: deployed
REVISION: 3
DESCRIPTION: Upgrade complete
```

```
$ kubectl rollout status deployment/nq --timeout=120s
Waiting for deployment "nq" rollout to finish: 1 old replicas are pending termination...
Waiting for deployment "nq" rollout to finish: 1 old replicas are pending termination...
deployment "nq" successfully rolled out
```

```
$ kubectl rollout history deployment/nq
deployment.apps/nq 
REVISION  CHANGE-CAUSE
1         <none>
2         <none>

```

```
$ kubectl get pods
NAME                  READY   STATUS        RESTARTS   AGE
nq-58ccb8ff4b-j2bbw   1/1     Terminating   0          26s
nq-6f55d6f4dc-7wdgs   1/1     Running       0          7s
```

## HPA with a real CPU reading

```
$ kubectl run load --image=busybox:1.36 --restart=Never -- /bin/sh -c 'for i in 1 2 3 4 5 6; do (while true; do wget -q -O- http://nq/health >/dev/null; done) & done; wait'
pod/load created
```

```
$ kubectl top pods
NAME                  CPU(cores)   MEMORY(bytes)   
load                  4850m        12Mi            
nq-6f55d6f4dc-4xhkd   5m           91Mi            
nq-6f55d6f4dc-7kfvb   10m          91Mi            
nq-6f55d6f4dc-7wdgs   85m          93Mi            
```

```
$ kubectl get hpa nq
NAME   REFERENCE       TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
nq     Deployment/nq   cpu: 464%/70%   1         3         3          117s
```

```
$ kubectl get hpa nq
NAME   REFERENCE       TARGETS         MINPODS   MAXPODS   REPLICAS   AGE
nq     Deployment/nq   cpu: 245%/70%   1         3         3          2m42s
```

```
$ kubectl get pods
NAME                  READY   STATUS    RESTARTS   AGE
load                  1/1     Running   0          2m
nq-6f55d6f4dc-4xhkd   1/1     Running   0          87s
nq-6f55d6f4dc-7kfvb   1/1     Running   0          87s
nq-6f55d6f4dc-7wdgs   1/1     Running   0          2m7s
```
