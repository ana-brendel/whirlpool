# whirlpool
`whirlpool` is a _property-directed_ control plane verifier. It is implemented as a [Batfish](https://batfish.org/) question, and as such is accessible via the [_pybatfish_](https://github.com/batfish/pybatfish) Python client.

**`whirlpool` implementation: https://github.com/ana-brendel/batfish/tree/whirlpool (branch: whirlpool)**

This repo includes a pointer to the fork of Batfish above which includes the implementation of `whirlpool` associated with the NSDI paper and instructions for running `whirlpool`. Additionally, the _notebooks_ directory contains Jupyter notebooks which show examples of using `whirlpool`. The _benchmarks_ directory contains instructions and source code for running the benchmarks which we used to evaluate `whirlpool` in the paper which is currently under submission.

[**NOTE**] When you clone this repo (if you want to run the version of whirlpool associated with the NSDI '27 paper), be sure to clone with the `--recurse-submodules` tag. Otherwise the submodule containing Batfish with the whirlpool questions will not properly clone. If you forget, you can run `git submodule update --init --recursive` in this repo to effective clone all of the submodules. The branch that the submodule points to is `whirlpool.v1`, so you can also run it directly from the fork if you prefer.

### Getting Started
In order to install, build and run the version of Batfish which contains `whirlpool, do the following:
1. Follow these [instructions](https://github.com/ana-brendel/batfish/blob/master/docs/building_and_running/README.md) from the Batfish repo to download support for building with Bazel (which is the framework used to build and run Batfish). Specifically, the prerequistes are: Java 17 JDK, Python 3.10 or later, git, and [bazelisk](https://github.com/bazelbuild/bazelisk#installation).
2. You should create a virtual python environment. You will have to install any dependencies including `pybatfish`. The `pybatfish` instructions might be helpful if you get stuff; they're located [here](https://github.com/batfish/pybatfish/blob/master/README.md). To do this and install dependencies, run the following commands:
```
directory % cd .../whirlpool
directory/whirlpool % python3 -m venv .
directory/whirlpool % source ./bin/activate
directory/whirlpool % pip install pandas 
directory/whirlpool % pip install jinja2 
directory/whirlpool % pip install jupyter 
directory/whirlpool % python3 -m pip install --upgrade pip
directory/whirlpool % python3 -m pip install --upgrade pybatfish
```

### Running Verification with Batfish on Examples
_**To run Batfish with `whirlpool`, execute the following commands:**_
```
directory % cd whirlpool/batfish
directory/whirlpool/batfish % ./tools/bazel_run.sh
```
This command will not terminate, but it will start the Batfish process so that the `pybatfish` client can query. It should tell you `Build completed successfully` and then continue running the program in the page waiting for the `pybatfish` client to query.

The jupyter notebooks (`IsolationExamples.ipynb` and `ReachabilityExamples.ipynb`) within the _notebooks_ directory contain descriptions of the API and examples of how `whirlpool` can be used. These notebooks include how to make safety property verification queries and liveness property verification queries respectively.

### Running Benchmarks
To run the (publicly available) benchmarks which we used to evaluate `whirlpool`, please refer to the README in the [_benchmarks_](/benchmarks/README.md) directory. The benchmarks are located on the `nsdi_27_artifact` branch, so if you don't see any of the benchmarks scripts or notes, make sure you're on that branch.

### `whirlpool` Versions
The different versions or iterations of `whirlpool` are kept as different branches in this fork of [Batfish](https://github.com/ana-brendel/batfish). Those branches and their descriptions are listed below:

#### [`whirlpool`](https://github.com/ana-brendel/batfish/tree/whirlpool)
This will be the must recent branch or the most comprehensive version. Currently, this branch matches the version 1 branch.

#### [`whirlpool.v1`](https://github.com/ana-brendel/batfish/tree/whirlpool.v1)
This is the version associated with the NSDI '27 paper, and this is also the version that is pinned in this repo as the batfish module.

#### [`whirlpool.v2`](https://github.com/ana-brendel/batfish/tree/whirlpool.v2)
This is a more recent version of `whirlpool` being developed, it currently makes the following additions to `whirlpool`:
- Interference considers route preference. A competing route doesn’t count as interference if BGP would prefer routes from the “good” path over it, based on weight, local preference, and AS-path length.
- Isolation and interference account for loop prevention and iBGP rules. Routes that BGP would drop are no longer reported as violations. That covers AS-path loops, route-reflection loops and iBGP routes that aren’t reflected. This is on by default and can be turned off.
- Good-path search only returns paths BGP could actually use. It no longer returns paths with loops or with invalid iBGP relaying.