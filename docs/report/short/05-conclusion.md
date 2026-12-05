# 5. Conclusion and Future Work

*Owner: joint.*

## 5.1 Future work: FYP II

Phase 2 (January to April 2027) makes CIM reason and act: static scanner findings and one trust score per tool and skill; correlation of the two planes (unchanged content with drifted behaviour is a trigger; changed content with drifted behaviour is a malicious-update candidate; changed content with normal behaviour and valid provenance is a legitimate update); quarantine, verified rollback and re-baselining; remote attestation of the monitor with an off-host verifier; plain-words narration of alerts by a local language model; and a full adversarial evaluation against two baseline detectors at a matched false-positive rate. It also covers running the monitor as its own user, forcing every call and run through CIM, a desktop operator application and cloud hosting.

## 5.2 Conclusion

FYP I set out to make the tools and skills of an AI agent observable: to notice when approved content changes, and when unchanged content starts to behave differently. CIM does both from one command line, on one host. It pins every MCP tool and hashes every skill file and names each later change; it captures every MCP call through a proxy that adds a tenth of a millisecond, traces every skill run in its own cgroup, and flags behaviour a tool or skill never showed before; and it keeps everything in one hash-chained store whose past cannot be edited without detection.
