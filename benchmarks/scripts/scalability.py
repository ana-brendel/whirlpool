# Common imports
from common import minutesFromSeconds

# Experiment specific imports
from api.startup import create
from block_to_external import blockToExternal,blockToExternalCoverViolations, blockToExternalWithIsolation
from reachability import ingressNodeReachesWithInterference,ingressNodeReaches

from layer_edges import edges_for_k as getViolationsForOffsetEBGP

def getViolationsForOffset(offset,ebgp):
    if ebgp:
        return getViolationsForOffsetEBGP(offset)
    else:
        violations = []
        for i in range(offset):
            violations += [f"chic_l{i+1}-re0 -> 10.5.{i}.129"]
            violations += [f"chic_l{i+1}-re0 -> 10.2.{i}.192"]
            violations += [f"chic_l{i+1}-re0 -> 10.2.{i}.191"]
            violations += [f"chic_l{i+1}-re0 -> 10.5.{i}.128"]
            violations += [f"losa_l{i+1}-re0 -> 10.5.{i}.85"]
            violations += [f"newy_l{i+1}-re0 -> 10.0.{i}.45"]
        return violations

def runSafetyScalabilityLayer(ebgp,layer,batch):
    networkName = f"{layer}_layers_network"
    snapshotName = f"{layer}_layers_snapshot"
    snapshot = f"../scaling/network_k{layer}"
    
    bf = create(networkName,snapshotName,snapshot)
    runtime_violations = 0
    violation_checksum = True
    runtime_no_violations = 0
    no_violation_checksum = True
    for i in range(batch):
        # print("isolating")
        # (cex,time) = blockToExternalWithIsolation(bf,dp=False)
        # assert False
        (cex,time) = blockToExternal(bf,dp=False)
        print(f"... block to external runtime {time} (counterexamples {cex})")
        runtime_violations += time
        violation_checksum = violation_checksum and (cex != 0)
        (cex,time) = blockToExternalCoverViolations(bf,getViolationsForOffset(layer,ebgp),dp=False)
        print(f"... block to external no violations runtime {time} (counterexamples {cex})")
        runtime_no_violations += time
        no_violation_checksum = no_violation_checksum and (cex == 0)
    avg_violations = round(runtime_violations / batch,3)
    avg_no_violations = round(runtime_no_violations / batch,3)
    return (avg_violations,violation_checksum,avg_no_violations,no_violation_checksum)

def runSafetyScalability(ebgp,layers,batch):
    print("The number of violations corresponds to the number of incoming edges whose incoming assumption does not imply the inferred invariant.\n")
    for layer in layers:
        print(f"Running for [Layer {layer}] [averaged over {batch} runs]")
        (t1,c1,t2,c2) = runSafetyScalabilityLayer(ebgp,layer,batch)
        (minutes,seconds) = minutesFromSeconds(t1)
        print(f"- Avg Runtime (s) with Violation: {t1} s (checksum {c1}) -- {minutes} mins, {seconds} seconds")
        (minutes,seconds) = minutesFromSeconds(t2)
        print(f"- Avg Runtime (s) without Violation: {t2} s (checksum {c2}) -- {minutes} mins, {seconds} seconds")
        print()

def runLivenessScalabilityLayer(ebgp,layer,batch):
    networkName = f"{layer}_layers_network"
    snapshotName = f"{layer}_layers_snapshot"
    
    snapshot = f"../scaling/network_k{layer}"

    bf = create(networkName,snapshotName,snapshot)

    if ebgp:
        target = f"wash-l{layer}"
        ingress = "atla-l1 -> chic-l1"
    else:
        target = f"wash_l{layer}-re0"
        ingress = "atla_l1-re0 -> chic_l1-re0"

    goodPath_interference = 0
    goodPath_interference_checksum = True
    goodPath_noInterference = 0
    goodPath_noInterference_checksum = True
    noGoodPath_time = 0
    noGoodPath_checksum = True
    for i in range(batch):
        (goodPath,hasInterference,time) = ingressNodeReaches(bf,target,ingress,dp=False)
        cex = goodPath != None and not hasInterference
        print(f"... good path without interference runtime {time} (good path = {goodPath != None}, inference = {hasInterference})")
        goodPath_noInterference += time
        goodPath_noInterference_checksum = goodPath_noInterference_checksum and cex
        (goodPath,hasInterference,time) = ingressNodeReachesWithInterference(bf,target,ingress,dp=False)
        cex = goodPath != None and hasInterference
        print(f"... good path with interference runtime {time} (good path = {goodPath != None}, inference = {hasInterference})")
        goodPath_interference += time
        goodPath_interference_checksum = goodPath_interference_checksum and cex
        
    avg_goodPath_interference = round(goodPath_interference / batch,3)
    avg_goodPath_noInterference = round(goodPath_noInterference / batch,3)
    avg_noGoodPath_time = round(noGoodPath_time / batch,3)
    return (avg_goodPath_interference,goodPath_interference_checksum,avg_goodPath_noInterference,goodPath_noInterference_checksum,avg_noGoodPath_time,noGoodPath_checksum)

def runLivenessScalability(ebgp,layers,batch):
    print("The number of violations corresponds to the number of incoming edges whose incoming assumption does not imply the inferred invariant.\n")
    for layer in layers:
        print(f"Running for [Layer {layer}]")
        (t1,c1,t2,c2,t3,c3) = runLivenessScalabilityLayer(ebgp,layer,batch)
        (minutes,seconds) = minutesFromSeconds(t1)
        print(f"- Avg Runtime (s) with Good Path + Interference: {t1} s (checksum {c1}) -- {minutes} mins, {seconds} seconds")
        (minutes,seconds) = minutesFromSeconds(t2)
        print(f"- Avg Runtime (s) with Good Path + Not Interference: {t2} s (checksum {c2}) -- {minutes} mins, {seconds} seconds")
        print()