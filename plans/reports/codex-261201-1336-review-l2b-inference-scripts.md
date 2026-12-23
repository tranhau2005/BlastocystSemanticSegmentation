The review found three issues that should be addressed before using teardown or batch invocation.

1. **[P1] L2 teardown deletes shared L0 resources.** [teardown.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2b-inference-scripts/scripts/aws/teardown.py:43) discovers the configured IAM role and budget regardless of the selected lab. Consequently, `--lab L2 --yes` deletes both even when they belong to the L0 foundation. The L2 tests stub them as missing, so they do not expose this case. Restrict shared foundation deletion to its intended selection.

2. **[P1] Teardown proceeds while endpoint deletion is still asynchronous.** [teardown.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2b-inference-scripts/scripts/aws/teardown.py:163) immediately deletes the endpoint configuration, model and potentially execution role after requesting endpoint deletion. AWS says associated cleanup is asynchronous and warns against deleting or revoking the execution role’s permissions during it. Wait for endpoint deletion and preserve the role until AWS cleanup is complete. [AWS DeleteEndpoint documentation](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_DeleteEndpoint.html)

3. **[P2] Batch invocation can overwrite results for nested inputs.** [invoke_endpoint.py](/mnt/sda2/Hau/Hau/blastocyst-wt/l2b-inference-scripts/scripts/aws/invoke_endpoint.py:156) flattens every input key to its basename. For example, `input/a/image.bmp` and `input/b/image.bmp` both write `output/image.bmp.out`; the second result overwrites the first. Preserve a unique relative path or reject collisions before invoking. AWS documents corresponding output subfolders for Batch Transform. [AWS SageMaker SDK reference](https://docs.aws.amazon.com/AWSJavaScriptSDK/latest/AWS/SageMaker.html)

The four requested boto3 request shapes pass validation against the installed botocore models, including `ExpectedBucketOwner`. This establishes local input-shape validity, not AWS service acceptance. The parity Dice calculation uses the existing shape-checked metric and returns 1.0 for two empty masks.

There is one **contract ambiguity** to resolve: the requested transform job sets `BatchStrategy=SingleRecord` with `SplitType=None`, while [AWS’s API documentation](https://docs.aws.amazon.com/sagemaker/latest/APIReference/API_CreateTransformJob.html) says enabling a batch strategy requires a splittable type. The implementation matches the supplied contract; service behavior was not verified.

Both requested pytest commands exited before collection because pytest could not create capture files in any temporary directory under the read-only sandbox. No tests passed or failed. I did not write a report file because the workspace is read-only and the task prohibited edits.

Status: DONE_WITH_CONCERNS  
Summary: Reviewed the complete `git diff HEAD` against the implementation contract and identified three actionable safety or data-loss findings.  
Concerns/Blockers: Both test runs require a writable temporary directory; the Batch Transform parameter combination remains unverified against the service.