# Common imports
import sys
from common import minutesFromSeconds

# Experiment specific imports
from no_martian import run as run_no_martian_batched
from block_to_external import run_no_strip_batched
from block_to_external import run as run_bte_batched
from scalability import runSafetyScalability,runLivenessScalability

def comparisons(batch):
    print("The number of violations corresponds to the number of incoming edges whose incoming assumption does not imply the inferred invariant.\n")
    print("NO MARTIANS")
    (avg_runtime,checksum) = run_no_martian_batched(batch)
    (minutes,seconds) = minutesFromSeconds(avg_runtime)
    print(f"- Avg Runtime (s): {avg_runtime} s (passed {checksum}) -- {minutes} mins, {seconds} seconds")
    print()
    print("BLOCK TO EXTERNAL")
    (a1,a2,b1,b2,c1,c2) = run_bte_batched(batch)
    # for (label,runtime,checksum) in [("with Violation",a1,a2),("without Violation",b1,b2),("Isolating Violations",c1,c2)]:
    for (label,runtime,checksum) in [("with Violation",a1,a2),("without Violation",b1,b2)]:
        (minutes,seconds) = minutesFromSeconds(runtime)
        print(f"- Avg Runtime (s) {label}: {runtime} s (passed {checksum}) -- {minutes} mins, {seconds} seconds")
    (avg_runtime,checksum) = run_no_strip_batched(batch)
    (minutes,seconds) = minutesFromSeconds(avg_runtime)
    print(f"- Avg Runtime to Verify No Node Strips BTE: {avg_runtime} s (passed {checksum}) -- {minutes} mins, {seconds} seconds")
    print()

if __name__ == "__main__":
    if len(sys.argv) != 3 and len(sys.argv) != 4 and len(sys.argv) != 5 and len(sys.argv) != 6:
        print("Expects at least 2 command line arguments.")
        print("The first should be the type of benchmark to run (internet2 or isolationScale or reachabilityScale).")
        print("The second should be the number of times the test should run and be averaged.")
        print("For isolationScale and reachabilityScale, you need to provide iBGP or eBGP as a third arugment.")
    TEST_TYPE = sys.argv[1]
    BATCH_SIZE = int(sys.argv[2])
    print()
    if TEST_TYPE == "internet2" and len(sys.argv) == 3:
        comparisons(BATCH_SIZE)
    elif TEST_TYPE == "isolationScale":
        tests = [50,75,100,125,150,175,200]
        if len(sys.argv) == 4:
            useEBGPNetwork = sys.argv[3] == "eBGP"
            runSafetyScalability(useEBGPNetwork,tests,BATCH_SIZE)
        elif len(sys.argv) == 6:
            useEBGPNetwork = sys.argv[5] == "eBGP"
            lowest = int(sys.argv[3])
            highest = int(sys.argv[4])
            assert lowest in tests and highest in tests, "Ranges provided not in the set of tests (50,75,100,125,150,175,200)"
            restricted = list(filter(lambda l: lowest <= l and l <= highest,tests))
            runSafetyScalability(useEBGPNetwork,restricted,BATCH_SIZE)
        else:
            print("Either no range is provided, or user provides the smallest (inclusive) and largest (inclusive) test to run (out of 50,75,100,125,150,175,200).")
    elif TEST_TYPE == "reachabilityScale":
        tests = [50,100,150,200,250,300]
        if len(sys.argv) == 4:
            useEBGPNetwork = sys.argv[3] == "eBGP"
            runLivenessScalability(useEBGPNetwork,tests,BATCH_SIZE)
        elif len(sys.argv) == 6:
            useEBGPNetwork = sys.argv[5] == "eBGP"
            lowest = int(sys.argv[3])
            highest = int(sys.argv[4])
            assert lowest in tests and highest in tests, "Ranges provided not in the set of tests (50,100,150,200,250,300)"
            restricted = list(filter(lambda l: lowest <= l and l <= highest,tests))
            runLivenessScalability(useEBGPNetwork,restricted,BATCH_SIZE)
        else:
            print("Invalid arguments: Either no range should be provided, or user should provide the smallest (inclusive) and largest (inclusive) test to run (out of 50,100,150,200,250,300).")
    else:
        print("The first argument should be either \'internet2\' or \'isolationScale\' or \'reachabilityScale\'.")

