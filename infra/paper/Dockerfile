FROM public.ecr.aws/lambda/python:3.12

COPY infra/paper/requirements.txt ${LAMBDA_TASK_ROOT}/requirements.txt
RUN pip install --no-cache-dir -r ${LAMBDA_TASK_ROOT}/requirements.txt

COPY src ${LAMBDA_TASK_ROOT}/src
COPY scripts/__init__.py ${LAMBDA_TASK_ROOT}/scripts/__init__.py
COPY scripts/paper_trade_us_gulf.py ${LAMBDA_TASK_ROOT}/scripts/paper_trade_us_gulf.py
COPY scripts/aws_paper_handler.py ${LAMBDA_TASK_ROOT}/aws_paper_handler.py

CMD ["aws_paper_handler.handler"]
