# Benchmarks
This directory contains the benchmarks that we used to evaluate `whirlpool`. There are two sets of experiments: (1) verifying properties of the _Internet2_ benchmark used for evaluation in prior works to see how our tool performs and (2) scalability tests that run both isolation and reachability queries on modifications of the _Internet2_ configurations in order to see how the tool scales. In our paper, we additionally cited an evaluation performed on regional data centers for a large cloud service provider, but these are private networks so we cannot share those benchmarks/evaluations. They are described in the paper.

### Getting Started
You should follow the instructions in this repo's main [README](../README.md) to install, build and run Batfish with `whirlpool`. Before running the different benchmarks, you should have Batfish with `whirlpool` running in its own terminal/shell. To do so, as stated in the README, in a fresh terminal run:
```
directory % cd whirlpool/batfish
directory/whirlpool/batfish % ./tools/bazel_run.sh
```

The following benchmarks should be ran in a separate terminal window. In order to guarantee that all of the correct dependencies are downloaded, be sure to run them from the Python environment which was set up in this repo's main [README](../README.md). This is done by just calling `% source ./bin/activate`.

### Internet2 Benchmarks
There are two properties which prior work verifies for the _Internet2_ benchmarks.
* The _No Martians_ property verifies that no routers in the network accept any martain prefixes (a predetermined set of bad prefixes).
* The _Block to External_ property verifies that no router advertises routes with a particular commmunity to neighbors outside the network.

To run the _Internet2_ benchmarks, you should run the following command from the _scripts_ directory:
`% python3 run.py internet2 n` where _n_ is the number of times each test is ran to be averaged.

The results should print out to the terminal and look something like the following. These results came from averaging _three_ runs.
```
The number of violations corresponds to the number of incoming edges whose incoming assumption does not imply the inferred invariant.

NO MARTIANS
- Avg Runtime (s): 80.8 s (passed True) -- 1.0 mins, 20.799999999999997 seconds

BLOCK TO EXTERNAL
- Avg Runtime (s) with Violation: 72.65 s (passed True) -- 1.0 mins, 12.650000000000006 seconds
- Avg Runtime (s) without Violation: 72.62 s (passed True) -- 1.0 mins, 12.620000000000005 seconds
- Avg Runtime to Verify No Node Strips BTE: 8.617999999999999 s (passed True) -- 0.0 mins, 8.617999999999999 seconds
```

In order to see the queries and results that are taking place in the scripts cited above, you can look at the Jupyter notebook [scripts/internet2tests.ipynb](scripts/internet2tests.ipynb).

### Scalability Tests
There are two scalability tests that we used to evaluate `whirlpool`; one for isolation properties and one for reachability properties. Both sets of tests were ran on modified versions of the _Internet2_ network. We layered the network to increase the number of edges and nodes in the network. Each layer in the modified network is the same as the original _Internet2_ network and each node in a given layer is connected to that same node on the layers above and below the one it is on.

Before running the scalability tests, you'll need to generate all of the configs for each layer. You can do so by running the following commands (the flag of eBGP vs iBGP indicates whether the edges between the layers are eBGP or iBGP):
```
whirlpool/batfish/benchmarks % cd scripts
whirlpool/batfish/benchmarks/scripts % bash create_scalability_tests.sh <eBGP|iBGP>
```

To run the scalability tests for the **isolation** property, you should run the following command in the _benchmarks/scripts_ directory:
`% python3 run.py isolationScale n <eBGP|iBGP>` where _n_ is the number of times each test is ran to be averaged and _<eBGP|iBGP>_ is a flag indicating whether to use the layered network that has eBGP edges between the layers (or iBGP)

**[Note!]** When running the scalability tests, depending what size you go up to, you might need to run `Batfish` with a larger heap in order to have sufficient memory to store all of the invariants. To update, you should change the flag around line 19 in `tools/bazel_run.sh` to be: `--jvm_flag=-Xmx64g`. It should originally read: `--jvm_flag=-Xmx16g`.

The results print out to the terminal and look like the following.  This output came from running a version of the script which doesn't include all layers, for example in this case it just ran tests with 50 and 75 layers (each test ran once). The command was: `% python3 run.py isolationScale 1 50 75 eBGP`. The possible layers for the scalability tests for isolation are: 50,75,100,125,150,175.

```
Running for [Layer 50] [averaged over 1 runs]
... block to external runtime 194.48 (counterexamples 13400)
... block to external no violations runtime 193.01 (counterexamples 0)
- Avg Runtime (s) with Violation: 194.48 s (checksum True) -- 3.0 mins, 14.47999999999999 seconds
- Avg Runtime (s) without Violation: 193.01 s (checksum True) -- 3.0 mins, 13.009999999999991 seconds

Running for [Layer 75] [averaged over 1 runs]
... block to external runtime 243.88 (counterexamples 20100)
... block to external no violations runtime 283.18 (counterexamples 0)
- Avg Runtime (s) with Violation: 243.88 s (checksum True) -- 4.0 mins, 3.8799999999999955 seconds
- Avg Runtime (s) without Violation: 283.18 s (checksum True) -- 4.0 mins, 43.18000000000001 seconds
```

To run the scalability tests for the **reachability** property, you should run the following command in the _scripts_ directory:
`% python3 run.py reachabilityScale n <eBGP|iBGP>` where _n_ is the number of times each test is ran to be averaged and _<eBGP|iBGP>_ is a flag indicating whether to use the layered network that has eBGP edges between the layers (or iBGP)

The results print out to the terminal and look like the following.  This output came from running a version of the script which doesn't include all layers, for example in this case it just ran tests with 50 and 75 layers (each test ran once). The command was: `% python3 run.py reachabilityScale 1 50 100 eBGP`. The possible layers for the scalability tests for isolation are: 50,100,150,200,250,300.

```
Running for [Layer 50]
... good path without interference runtime 142.22 (good path = True, inference = False)
... good path with interference runtime 139.2 (good path = True, inference = True)
... good path without interference runtime 137.69 (good path = True, inference = False)
... good path with interference runtime 140.66 (good path = True, inference = True)
- Avg Runtime (s) with Good Path + Interference: 139.93 s (checksum True) -- 2.0 mins, 19.930000000000007 seconds
- Avg Runtime (s) with Good Path + Not Interference: 139.955 s (checksum True) -- 2.0 mins, 19.955000000000013 seconds

Running for [Layer 100]
... good path without interference runtime 345.73 (good path = True, inference = False)
... good path with interference runtime 377.61 (good path = True, inference = True)
... good path without interference runtime 343.52 (good path = True, inference = False)
... good path with interference runtime 325.94 (good path = True, inference = True)
- Avg Runtime (s) with Good Path + Interference: 351.775 s (checksum True) -- 5.0 mins, 51.77499999999998 seconds
- Avg Runtime (s) with Good Path + Not Interference: 344.625 s (checksum True) -- 5.0 mins, 44.625 seconds
```